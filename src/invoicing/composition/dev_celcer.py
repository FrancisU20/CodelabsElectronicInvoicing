from collections.abc import Mapping
from json import loads
from re import fullmatch

from invoicing.application.restore.switch_package import PUBLISHER
from invoicing.composition.production_pilot import (
    PILOT_ISSUER,
    PILOT_READER,
    PILOT_STREAM,
    require_pilot,
)
from invoicing.composition.production_pilot import PREFIX as PRODUCTION_PREFIX
from invoicing.composition.reconcile_group import FANOUT_SETTING
from invoicing.composition.rehearsal_events import CONSUMER_QUEUES, queue_url
from invoicing.ports.services.certificate_scope import DEV_CELCER as DEV_CELCER
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.bulk_recovery_groups import BULK_RECOVERY_GROUPS as BULK_RECOVERY_GROUPS
from invoicing.ports.state.bulk_recovery_groups import GROUP_COUNT, BulkRecoveryGroups

TABLE = f"invoicing-{DEV_CELCER}"
PREFIX = f"{TABLE}-"
READER_NAME = PREFIX + "certificate-reader"
CELCER_STREAM = "CELCER_STREAM"
DISPATCHERS = frozenset({"issue-interactive", "issue-bulk", "authorization-poller"})


def recovery_groups(settings: Mapping[str, str]) -> BulkRecoveryGroups:
    if BULK_RECOVERY_GROUPS not in settings:
        if PILOT_ISSUER in settings:
            raise ValueError("Missing pilot recovery group")
        return BulkRecoveryGroups()
    prefix = PRODUCTION_PREFIX if PILOT_ISSUER in settings else PREFIX
    if settings["DEPLOYMENT_ENVIRONMENT"] != DEV_CELCER and PILOT_ISSUER not in settings:
        raise ValueError("Unexpected bulk recovery groups")
    if settings["AWS_LAMBDA_FUNCTION_NAME"] == prefix + "reconciler" and settings.get(
        FANOUT_SETTING
    ) != str(GROUP_COUNT):
        raise ValueError("Invalid Celcer reconciliation fan-out")
    groups = BulkRecoveryGroups.read(loads(settings[BULK_RECOVERY_GROUPS]))
    if PILOT_ISSUER in settings and groups != BulkRecoveryGroups.for_pilot(settings[PILOT_ISSUER]):
        raise ValueError("Invalid pilot recovery group")
    return groups


def require_isolation(settings: Mapping[str, str]) -> None:
    require_pilot(settings)
    if PILOT_ISSUER in settings:
        _require_resources(settings, PRODUCTION_PREFIX)
        return
    name = settings.get("AWS_LAMBDA_FUNCTION_NAME", "")
    table = settings.get("STATE_TABLE", "")
    if settings["DEPLOYMENT_ENVIRONMENT"] != DEV_CELCER:
        if name.startswith(PREFIX) or table == TABLE:
            raise ValueError("Unexpected Celcer deployment")
        return
    if (
        settings["FISCAL_ENVIRONMENT"] != FiscalEnvironment.CERTIFICATION
        or table != TABLE
        or not name.startswith(PREFIX)
        or "SRI_SIMULATOR_URL" in settings
        or "EMAIL_SIMULATOR_ARN" in settings
        or "REHEARSAL_RUN" in settings
    ):
        raise ValueError("Expected isolated Celcer resources in dev")
    _require_resources(settings, PREFIX)


def _require_resources(settings: Mapping[str, str], prefix: str) -> None:
    region = settings["AWS_REGION"]
    account = settings["DEPLOYMENT_ACCOUNT"]
    if (
        not _signing_matches(settings, region, account, prefix)
        or not _storage_matches(settings, region, account, prefix)
        or any(
            settings[key] != queue_url(region, account, prefix, component)
            for component, key in CONSUMER_QUEUES.items()
            if key in settings
        )
    ):
        raise ValueError(
            "Invalid pilot resources" if prefix == PRODUCTION_PREFIX else "Invalid Celcer resources"
        )


def _signing_matches(settings: Mapping[str, str], region: str, account: str, prefix: str) -> bool:
    component = settings["AWS_LAMBDA_FUNCTION_NAME"].removeprefix(prefix)
    bindings = {
        PILOT_READER,
        "CERTIFICATE_BUCKET",
        "CERTIFICATE_KEY",
        "CERTIFICATE_ROLE",
        "SIGNER_ARN",
    }
    actual = {key: settings[key] for key in bindings if key in settings}
    expected: dict[str, str] = {}
    if component in {"issue-interactive", "issue-bulk", "custody"}:
        expected["SIGNER_ARN"] = f"arn:aws:lambda:{region}:{account}:function:{prefix}signer"
    if component in {"custody", "signer"}:
        expected["CERTIFICATE_BUCKET"] = f"{prefix}certs-{account}-{region}"
    if component == "signer":
        role = f"arn:aws:iam::{account}:role/{READER_NAME}"
        if prefix == PRODUCTION_PREFIX:
            reader = settings.get(PILOT_READER, "")
            if not fullmatch(r"[A-Za-z0-9_+=,.@-]{1,64}", reader):
                return False
            expected[PILOT_READER] = reader
            role = f"arn:aws:iam::{account}:role/{reader}"
        expected["CERTIFICATE_ROLE"] = role
    if component == "custody":
        key = settings.get("CERTIFICATE_KEY", "")
        pattern = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
        if not fullmatch(f"arn:aws:kms:{region}:{account}:key/{pattern}", key):
            return False
        expected["CERTIFICATE_KEY"] = key
    return actual == expected


def _storage_matches(settings: Mapping[str, str], region: str, account: str, prefix: str) -> bool:
    buckets = (
        ("journal", "fiscal", "staging") if "STAGING_BUCKET" in settings else ("journal", "fiscal")
    )
    return all(
        settings.get(f"{purpose.upper()}_BUCKET") == f"{prefix}{purpose}-{account}-{region}"
        for purpose in buckets
    )


def deployment_source(settings: Mapping[str, str], *, stream: bool) -> str:
    pilot = PILOT_ISSUER in settings
    prefix = PRODUCTION_PREFIX if pilot else PREFIX
    name = settings["AWS_LAMBDA_FUNCTION_NAME"]
    component = name.removeprefix(prefix)
    region = settings["AWS_REGION"]
    account = settings["DEPLOYMENT_ACCOUNT"]
    if stream:
        source = settings.get(PILOT_STREAM if pilot else CELCER_STREAM, "")
        expected = f"arn:aws:dynamodb:{region}:{account}:table/{settings['STATE_TABLE']}/stream/"
        if component != PUBLISHER or not source.startswith(expected) or source == expected:
            raise ValueError("Missing deployment stream binding")
        return source
    if component not in CONSUMER_QUEUES:
        raise ValueError("Missing deployment consumer binding")
    return f"arn:aws:sqs:{region}:{account}:{name}"
