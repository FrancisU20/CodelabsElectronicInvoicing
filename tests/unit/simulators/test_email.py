from json import dumps, loads

import pytest

from simulators.email.return_events import ReturnEvents
from simulators.email.service import handle_email
from tests.fakes.memory_simulator_store import MemorySimulatorStore

pytestmark = pytest.mark.arch("§10.1")
RUN = "synthetic-001"
ATTEMPT = "attempt-001"
SINK = ReturnEvents()
SEND = {
    "operation": "send",
    "runId": RUN,
    "recipient": f"{RUN}.1@simulator.invalid",
    "deliveryAttemptId": ATTEMPT,
    "environment": "dev",
}


def test_email_server_error_after_acceptance_keeps_message() -> None:
    store = MemorySimulatorStore()
    handle_email(
        store,
        {
            "operation": "register_scenario",
            "runId": RUN,
            "deliveryAttemptId": ATTEMPT,
            "scenario": "SERVER_ERROR_AFTER_ACCEPTANCE",
        },
        SINK,
    )
    assert handle_email(store, SEND, SINK) == {"outcome": "SERVER_ERROR"}
    (stored,) = store.records(f"RUN#{RUN}", "MESSAGE#")
    assert stored.attributes["deliveryAttemptId"] == ATTEMPT


def test_emitted_events_follow_requested_order_and_timestamps() -> None:
    store = MemorySimulatorStore()
    accepted = handle_email(store, SEND, SINK)
    assert accepted["outcome"] == "ACCEPTED"
    message_id = accepted["messageId"]
    events = [
        {
            "provider": "ses",
            "kind": "complaint",
            "timestamp": "2026-07-11T09:00:00Z",
            "messageId": message_id,
            "environment": "production",
        },
        {
            "provider": "brevo",
            "kind": "delivery",
            "timestamp": "2026-07-10T09:00:00Z",
            "messageId": message_id,
        },
    ]
    emitted = handle_email(
        store, {"operation": "emit_events", "runId": RUN, "events": events}, SINK
    )
    complaint, delivery = loads(dumps(emitted))["events"]
    ses = loads(complaint["Records"][0]["Sns"]["Message"])
    assert ses["complaint"]["timestamp"] == events[0]["timestamp"]
    assert ses["mail"]["tags"] == {"deliveryAttemptId": [ATTEMPT], "environment": ["production"]}
    assert delivery["event"] == "delivered" and delivery["ts_event"] == 1_783_674_000


@pytest.mark.parametrize(
    "recipient", ["another.1@simulator.invalid", "synthetic-001.1@example.com"]
)
def test_send_rejects_out_of_run_or_real_recipients(recipient: str) -> None:
    store = MemorySimulatorStore()
    with pytest.raises(ValueError, match="synthetic dev recipient"):
        handle_email(store, {**SEND, "recipient": recipient}, SINK)
    assert store.records(f"RUN#{RUN}", "MESSAGE#") == ()
