from collections.abc import Mapping
from re import escape, fullmatch

from invoicing.adapters.dynamodb.rehearsal_writer import RehearsalWriter
from invoicing.application.restore.rehearsal_binding import REHEARSAL_PREFIX
from invoicing.application.restore.switch_package import PUBLISHER
from invoicing.domain.hashing.canonical_json import JsonValue

STREAM_SETTING = "REHEARSAL_STREAM"
QUEUE_VARIABLES = {
    "issue-interactive": "INTERACTIVE_QUEUE",
    "authorization-poller": "AUTHORIZATION_QUEUE",
    "delivery-worker": "DELIVERY_QUEUE",
}
CONSUMER_QUEUES = {
    **QUEUE_VARIABLES,
    "issue-bulk": "BULK_QUEUE",
    "batch-importer": "IMPORT_QUEUE",
}


def queue_settings(component: str, urls: Mapping[str, str]) -> dict[str, str]:
    if component in {PUBLISHER, "reconciler"}:
        return dict(urls)
    if component == "batch-importer":
        return {"IMPORT_QUEUE": urls["IMPORT_QUEUE"]}
    if component not in CONSUMER_QUEUES:
        return {}
    selected = {key: urls[key] for key in QUEUE_VARIABLES.values()}
    if component == "issue-bulk":
        selected["BULK_QUEUE"] = urls["BULK_QUEUE"]
    return selected


def queue_url(region: str, account: str, prefix: str, component: str) -> str:
    return f"https://sqs.{region}.amazonaws.com/{account}/{prefix}{component}"


def require_queues(settings: Mapping[str, str], writer: RehearsalWriter) -> None:
    supplied = {key: settings[key] for key in CONSUMER_QUEUES.values() if key in settings}
    if not supplied:
        return
    component = settings["AWS_LAMBDA_FUNCTION_NAME"].removeprefix(REHEARSAL_PREFIX)
    urls = {
        key: queue_url(
            settings["AWS_REGION"],
            settings["DEPLOYMENT_ACCOUNT"],
            f"{REHEARSAL_PREFIX}{writer.run_id.hex}-",
            label,
        )
        for label, key in CONSUMER_QUEUES.items()
    }
    if supplied != queue_settings(component, urls):
        raise ValueError("Unexpected rehearsal publication queues")


def expected_source(settings: Mapping[str, str], writer: RehearsalWriter, *, stream: bool) -> str:
    region = settings["AWS_REGION"]
    account = settings["DEPLOYMENT_ACCOUNT"]
    component = settings["AWS_LAMBDA_FUNCTION_NAME"].removeprefix(REHEARSAL_PREFIX)
    if stream:
        source = settings.get(STREAM_SETTING, "")
        prefix = f"arn:aws:dynamodb:{region}:{account}:table/{writer.table}/stream/"
        if component != PUBLISHER or not fullmatch(
            escape(prefix) + r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}",
            source,
        ):
            raise ValueError("Missing rehearsal stream binding")
        return source
    name = f"{REHEARSAL_PREFIX}{writer.run_id.hex}-{component}"
    variable = CONSUMER_QUEUES.get(component)
    if not variable or not settings.get(variable):
        raise ValueError("Missing rehearsal queue binding")
    return f"arn:aws:sqs:{region}:{account}:{name}"


def require_sources(records: list[JsonValue], expected: str) -> None:
    if not records or not all(
        isinstance(record, dict) and record.get("eventSourceARN") == expected for record in records
    ):
        raise ValueError("Unexpected rehearsal event source")
