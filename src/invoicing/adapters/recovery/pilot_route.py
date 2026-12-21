from datetime import datetime
from re import fullmatch

from invoicing.adapters.dynamodb.pilot_writer import PilotWriter
from invoicing.application.restore.pilot_binding import PilotBinding
from invoicing.application.restore.pilot_destination import PilotDestination
from invoicing.domain.hashing.canonical_json import JsonValue

BASE_EXPORT = "invoicing-production-foundation:ExportsOutput"
TABLE_EXPORT = BASE_EXPORT + r"RefInvoicing([A-F0-9]{8})[A-F0-9]{8}"
STREAM_EXPORT = BASE_EXPORT + r"FnGetAttInvoicing([A-F0-9]{8})StreamArn[A-F0-9]{8}"

STREAM_PATTERN = (
    r"arn:aws:dynamodb:[a-z]{2}(?:-[a-z]+)+-[0-9]:[0-9]{12}:table/"
    r"(?P<table>[a-z0-9-]{3,255})/stream/"
    r"(?P<label>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3})"
)


def restored_destination(stream: str, binding: PilotBinding) -> PilotDestination:
    match = fullmatch(STREAM_PATTERN, stream)
    if not match:
        raise ValueError("Invalid pilot stream ARN")
    datetime.fromisoformat(match["label"])
    writer = PilotWriter(match["table"], binding)
    destination = PilotDestination(writer.table, stream)
    if not destination.source:
        raise ValueError("Expected a restored pilot table")
    return destination


def base_reference(reference: JsonValue, pattern: str) -> str:
    match reference:
        case {"Fn::ImportValue": str(export), **additional} if not additional:
            matched = fullmatch(pattern, export)
            if matched:
                return matched[1]
    raise ValueError("Invalid pilot foundation reference")


def pilot_destination(
    stream: JsonValue, binding: PilotBinding, workers: tuple[dict[str, JsonValue], ...]
) -> PilotDestination | None:
    if not isinstance(stream, str):
        logical = base_reference(stream, STREAM_EXPORT)
        if any(
            base_reference(worker.get("STATE_TABLE"), TABLE_EXPORT) != logical for worker in workers
        ):
            raise ValueError("Unexpected pilot table export")
        return None
    destination = restored_destination(stream, binding)
    account = stream.split(":")[4]
    if any(
        worker.get("STATE_TABLE") != destination.table
        or worker.get("DEPLOYMENT_ACCOUNT") != account
        for worker in workers
    ):
        raise ValueError("Unexpected pilot table or account")
    return destination
