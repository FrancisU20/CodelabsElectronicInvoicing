from collections.abc import Mapping
from os import environ
from re import fullmatch
from uuid import UUID

from boto3.session import Session
from botocore.config import Config

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.adapters.dynamodb.pilot_writer import PilotWriter
from invoicing.adapters.dynamodb.rehearsal_writer import RehearsalWriter
from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.adapters.s3.s3_object_store import S3ObjectStore
from invoicing.application.delivery.dev_ses_settings import DEV_SES_PROFILE
from invoicing.application.restore.switch_package import pilot_worker_binding
from invoicing.composition.dev_celcer import (
    DEV_CELCER,
    deployment_source,
    recovery_groups,
    require_isolation,
)
from invoicing.composition.metrics import Metrics
from invoicing.composition.no_faults import NoFaults
from invoicing.composition.production_pilot import PILOT_ISSUER
from invoicing.composition.rehearsal_events import (
    STREAM_SETTING,
    expected_source,
    require_queues,
    require_sources,
)
from invoicing.composition.system_clock import SystemClock
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

SIDE_EFFECT_CONFIG = Config(retries={"total_max_attempts": 1})
S3_CONFIG = Config(signature_version="s3v4")
REHEARSAL_PREFIX = "invoicing-rehearsal-"
PROVIDER_SETTINGS = frozenset(
    {
        DEV_SES_PROFILE,
        "EMAIL_SIMULATOR_ARN",
        "SRI_SIMULATOR_URL",
        "BREVO_API_KEY",
        "BREVO_WEBHOOK_KEY",
        "SES_TOPIC_ARN",
    }
)
REHEARSAL_SETTINGS = frozenset(
    {"WORKER_GENERATION", "REHEARSAL_RUN", "REHEARSAL_IDENTITY", STREAM_SETTING}
)


def _requires_rehearsal(settings: Mapping[str, str]) -> bool:
    names = (
        "STATE_TABLE",
        "AWS_LAMBDA_FUNCTION_NAME",
        "JOURNAL_BUCKET",
        "FISCAL_BUCKET",
        "STAGING_BUCKET",
    )
    return bool(REHEARSAL_SETTINGS.intersection(settings)) or any(
        settings.get(name, "").rpartition("/")[-1].startswith(REHEARSAL_PREFIX) for name in names
    )


def _isolated_storage(settings: Mapping[str, str]) -> bool:
    purposes = (
        ("journal", "fiscal", "staging") if "STAGING_BUCKET" in settings else ("journal", "fiscal")
    )
    account = settings.get("DEPLOYMENT_ACCOUNT", "")
    region = settings["AWS_REGION"]
    return bool(fullmatch("[0-9]{12}", account)) and all(
        settings.get(f"{purpose.upper()}_BUCKET")
        == f"{REHEARSAL_PREFIX}{purpose}-{account}-{region}"
        for purpose in purposes
    )


def _state_target(settings: Mapping[str, str]) -> str | RehearsalWriter | PilotWriter:
    table = settings["STATE_TABLE"]
    if PILOT_ISSUER in settings:
        binding = pilot_worker_binding(settings)
        if not binding or _requires_rehearsal(settings):
            raise ValueError("Invalid pilot writer configuration")
        return PilotWriter(table, binding)
    if not _requires_rehearsal(settings):
        return table
    return _rehearsal_target(settings, table)


def _rehearsal_target(settings: Mapping[str, str], table: str) -> RehearsalWriter:
    if PROVIDER_SETTINGS.intersection(settings):
        raise ValueError("Unexpected provider on passive rehearsal")
    function = settings.get("AWS_LAMBDA_FUNCTION_NAME", "")
    generation = settings.get("WORKER_GENERATION", "")
    run = settings.get("REHEARSAL_RUN", "")
    if (
        settings["DEPLOYMENT_ENVIRONMENT"] != "dev"
        or settings["FISCAL_ENVIRONMENT"] != FiscalEnvironment.CERTIFICATION
        or settings.get("DEFERRED_FEED") != "enabled"
        or not _isolated_storage(settings)
        or not function.startswith(REHEARSAL_PREFIX)
        or not fullmatch(
            REHEARSAL_PREFIX + r"restore-[a-f0-9]{32}(?:-restore-[a-f0-9]{32})?", table
        )
        or not fullmatch("[1-9][0-9]*", generation)
        or not fullmatch("[a-f0-9]{32}", run)
    ):
        raise ValueError("Invalid rehearsal configuration")
    writer = RehearsalWriter(
        table, settings.get("REHEARSAL_IDENTITY", ""), UUID(run), int(generation)
    )
    require_queues(settings, writer)
    return writer


class Runtime:
    def __init__(self, settings: Mapping[str, str] = environ) -> None:
        require_isolation(settings)
        groups = recovery_groups(settings)
        self.settings = settings
        self.state_target = _state_target(settings)
        self.session = Session(region_name=settings["AWS_REGION"])
        self.environment = FiscalEnvironment(settings["FISCAL_ENVIRONMENT"])
        self.dev = settings["DEPLOYMENT_ENVIRONMENT"] == "dev"
        self.clock = SystemClock()
        dimension = (
            "rehearsal"
            if isinstance(self.state_target, RehearsalWriter)
            else settings["DEPLOYMENT_ENVIRONMENT"]
        )
        self.observer = Metrics(dimension)
        self.store = DynamoStateStore(
            self.session.client("dynamodb"),
            self.state_target,
            metric=self.observer.increment,
            isolate_bulk=bool(groups.slots),
            bulk_groups=groups,
            deferred_feed=self.dev and settings.get("DEFERRED_FEED") == "enabled",
        )
        self.faults = NoFaults()

    def require_issuer(self, issuer: str) -> None:
        if self.settings.get(PILOT_ISSUER, issuer) != issuer:
            raise ValueError("Unexpected pilot issuer")

    def require_sources(self, records: list[JsonValue], *, stream: bool = False) -> None:
        if self.settings["DEPLOYMENT_ENVIRONMENT"] == DEV_CELCER or PILOT_ISSUER in self.settings:
            require_sources(records, deployment_source(self.settings, stream=stream))
            return
        if isinstance(self.state_target, RehearsalWriter):
            require_sources(
                records, expected_source(self.settings, self.state_target, stream=stream)
            )

    def objects(self, factory: type[S3ObjectStore] = S3ObjectStore) -> S3ObjectStore:
        return factory(
            self.session.client("s3", config=S3_CONFIG),
            EvidenceBuckets(
                self.settings["JOURNAL_BUCKET"],
                self.settings["FISCAL_BUCKET"],
                self.settings.get("STAGING_BUCKET"),
            ),
        )

    def secret(self, name: str) -> bytes:
        parameter = self.session.client("ssm").get_parameter(
            Name=self.settings[name], WithDecryption=True
        )["Parameter"]
        if parameter.get("Type") != "SecureString" or not parameter.get("Value"):
            raise ValueError("Expected a configured SecureString")
        return parameter["Value"].encode()
