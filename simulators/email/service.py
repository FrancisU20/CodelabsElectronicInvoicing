from collections.abc import Mapping
from datetime import UTC, datetime
from re import fullmatch

from simulators.email.event_request import EventRequest
from simulators.email.event_sink import EmailEventSink
from simulators.email.events import provider_event
from simulators.identifiers import new_id
from simulators.inputs import identifier, record, text
from simulators.simulator_record import SimulatorRecord
from simulators.simulator_store import SimulatorStore

ACCEPTED = "ACCEPTED"
SERVER_ERROR = "SERVER_ERROR"
SERVER_ERROR_AFTER_ACCEPTANCE = "SERVER_ERROR_AFTER_ACCEPTANCE"
DEV = "dev"


def handle_email(
    store: SimulatorStore, request: Mapping[str, object], sink: EmailEventSink
) -> dict[str, object]:
    run_id = identifier(request, "runId")
    partition = f"RUN#{run_id}"
    operation = text(request, "operation")
    if operation == "send":
        return _send(store, request, run_id)
    if operation == "calls":
        messages = [entry.attributes for entry in store.records(partition, "MESSAGE#")]
        return {"count": len(messages), "messages": messages}
    if operation == "emit_events":
        return {"events": _events(store, partition, request.get("events"), sink)}
    if operation == "register_scenario":
        scenario = text(request, "scenario")
        if scenario not in {ACCEPTED, SERVER_ERROR_AFTER_ACCEPTANCE}:
            raise ValueError("Unknown email scenario")
        attempt = identifier(request, "deliveryAttemptId")
        store.write(SimulatorRecord(partition, f"SCENARIO#{attempt}", {"scenario": scenario}))
        return {"registered": True}
    raise ValueError("Unknown email operation")


def _send(store: SimulatorStore, request: Mapping[str, object], run_id: str) -> dict[str, object]:
    recipient = text(request, "recipient")
    if request.get("environment") != DEV or not fullmatch(
        rf"{run_id}\.[0-9]{{1,9}}@simulator\.invalid", recipient
    ):
        raise ValueError("Expected a synthetic dev recipient for the run")
    attempt = identifier(request, "deliveryAttemptId")
    partition = f"RUN#{run_id}"
    identifier_value = new_id()
    message = {
        "messageId": identifier_value,
        "deliveryAttemptId": attempt,
        "environment": DEV,
        "recipient": recipient,
        "timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }
    if not store.write(
        SimulatorRecord(partition, f"MESSAGE#{identifier_value}", message), unique=True
    ):
        raise RuntimeError("Synthetic message identifier collision")
    scenario = store.read(partition, f"SCENARIO#{attempt}")
    if scenario and scenario.attributes["scenario"] == SERVER_ERROR_AFTER_ACCEPTANCE:
        return {"outcome": SERVER_ERROR}
    return {"outcome": ACCEPTED, "messageId": identifier_value}


def _events(
    store: SimulatorStore, partition: str, requests: object, sink: EmailEventSink
) -> list[dict[str, object]]:
    if not isinstance(requests, list) or len(requests) > 100 or not all(map(record, requests)):
        raise ValueError("Expected up to 100 event objects")
    parsed = [EventRequest.parse(request) for request in requests if record(request)]
    payloads = [_build_event(store, partition, request) for request in parsed]
    return [sink.emit(payload) for payload in payloads]


def _build_event(store: SimulatorStore, partition: str, request: EventRequest) -> dict[str, object]:
    message = store.read(partition, f"MESSAGE#{request.message_id}")
    if message is None:
        raise ValueError("Unknown synthetic message for the run")
    return provider_event(request, message.attributes)
