from collections.abc import Mapping
from json import loads
from re import fullmatch

from invoicing.application.restore.switch_package import PUBLISHER
from invoicing.composition.reconcile_group import FANOUT_SETTING
from invoicing.composition.rehearsal_events import CONSUMER_QUEUES, queue_url
from invoicing.ports.services.certificate_scope import DEV_CELCER as DEV_CELCER
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.bulk_recovery_groups import GROUP_COUNT, BulkRecoveryGroups

TABLE = f"invoicing-{DEV_CELCER}"
PREFIX = f"{TABLE}-"
READER_NAME = PREFIX + "certificate-reader"
CELCER_STREAM = "CELCER_STREAM"
BULK_RECOVERY_GROUPS = "BULK_RECOVERY_GROUPS"
DISPATCHERS = frozenset({"issue-interactive", "issue-bulk", "authorization-poller"})


def recovery_groups(settings: Mapping[str, str]) -> BulkRecoveryGroups:
    if BULK_RECOVERY_GROUPS not in settings:
        return BulkRecoveryGroups()
    if settings["DEPLOYMENT_ENVIRONMENT"] != DEV_CELCER:
        raise ValueError("Unexpected bulk recovery groups")
    if settings["AWS_LAMBDA_FUNCTION_NAME"] == PREFIX + "reconciler" and settings.get(
        FANOUT_SETTING
    ) != str(GROUP_COUNT):
        raise ValueError("Invalid Celcer reconciliation fan-out")
    return BulkRecoveryGroups.read(loads(settings[BULK_RECOVERY_GROUPS]))


def require_isolation(settings: Mapping[str, str]) -> None:
    name = settings.get("AWS_LAMBDA_FUNCTION_NAME", "")
    table = settings.get("STATE_TABLE", "")
    if settings["DEPLOYMENT_ENVIRONMENT"] != DEV_CELCER:
        if name.startswith(PREFIX) or table == TABLE:
            raise ValueError("Unexpected Celcer deployment")
        return
    region = settings["AWS_REGION"]
    account = settings["DEPLOYMENT_ACCOUNT"]
    if (
        settings["FISCAL_ENVIRONMENT"] != FiscalEnvironment.CERTIFICATION
        or table != TABLE
        or not name.startswith(PREFIX)
        or "SRI_SIMULATOR_URL" in settings
        or "EMAIL_SIMULATOR_ARN" in settings
        or not _signing_matches(settings, region, account)
        or "REHEARSAL_RUN" in settings
        or not _storage_matches(settings, region, account)
        or any(
            settings[key] != queue_url(region, account, PREFIX, component)
            for component, key in CONSUMER_QUEUES.items()
            if key in settings
        )
    ):
        raise ValueError("Expected isolated Celcer resources in dev")


def _signing_matches(settings: Mapping[str, str], region: str, account: str) -> bool:
    component = settings["AWS_LAMBDA_FUNCTION_NAME"].removeprefix(PREFIX)
    bindings = {"CERTIFICATE_BUCKET", "CERTIFICATE_KEY", "CERTIFICATE_ROLE", "SIGNER_ARN"}
    actual = {key: settings[key] for key in bindings if key in settings}
    expected: dict[str, str] = {}
    if component in {"issue-interactive", "issue-bulk", "custody"}:
        expected["SIGNER_ARN"] = f"arn:aws:lambda:{region}:{account}:function:{PREFIX}signer"
    if component in {"custody", "signer"}:
        expected["CERTIFICATE_BUCKET"] = f"{PREFIX}certs-{account}-{region}"
    if component == "signer":
        expected["CERTIFICATE_ROLE"] = f"arn:aws:iam::{account}:role/{READER_NAME}"
    if component == "custody":
        key = settings.get("CERTIFICATE_KEY", "")
        pattern = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
        if not fullmatch(f"arn:aws:kms:{region}:{account}:key/{pattern}", key):
            return False
        expected["CERTIFICATE_KEY"] = key
    return actual == expected


def _storage_matches(settings: Mapping[str, str], region: str, account: str) -> bool:
    buckets = (
        ("journal", "fiscal", "staging") if "STAGING_BUCKET" in settings else ("journal", "fiscal")
    )
    return all(
        settings.get(f"{purpose.upper()}_BUCKET") == f"{PREFIX}{purpose}-{account}-{region}"
        for purpose in buckets
    )


def celcer_source(settings: Mapping[str, str], *, stream: bool) -> str:
    name = settings["AWS_LAMBDA_FUNCTION_NAME"]
    component = name.removeprefix(PREFIX)
    region = settings["AWS_REGION"]
    account = settings["DEPLOYMENT_ACCOUNT"]
    if stream:
        source = settings.get(CELCER_STREAM, "")
        expected = f"arn:aws:dynamodb:{region}:{account}:table/{TABLE}/stream/"
        if component != PUBLISHER or not source.startswith(expected) or source == expected:
            raise ValueError("Missing Celcer stream binding")
        return source
    if component not in CONSUMER_QUEUES:
        raise ValueError("Missing Celcer consumer binding")
    return f"arn:aws:sqs:{region}:{account}:{name}"
