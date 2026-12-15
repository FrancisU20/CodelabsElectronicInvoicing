import json
from datetime import timedelta

import pytest

from invoicing.application.admission.admission_activator import AdmissionActivator
from invoicing.application.admission.admission_reconciler import AdmissionReconciler
from invoicing.application.admission.admission_records import admission_state_key, batch_header_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import (
    AFTER_ANCHOR,
    AFTER_COMMIT,
    AFTER_RESERVATION,
    AdmissionService,
)
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.admission.batch_envelope import INLINE_MAX_BYTES
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateOperation
from tests.acceptance.test_batch_reservation import BATCH_BODY, REFERENCE, TRANSPORT, BatchRig
from tests.acceptance.test_invoice_admission import (
    BUSINESS_KEY,
    FEED_EVENTS,
    FEED_HEAD,
    SCOPE,
    _validate_invoice,
)
from tests.acceptance.test_m2m_security import SecurityRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_queue import MemoryQueue
from tests.integration.acceptance_stores import AcceptanceStores

ROUTE = f"/v1/issuers/{SCOPE.issuer_id}/batches"
DEADLINE = timedelta(minutes=15)


def _post(
    service: AdmissionService,
    transport: str = TRANSPORT,
    body: str = BATCH_BODY,
    *,
    scope: AdmissionScope = SCOPE,
) -> HttpResponse:
    return InvoiceHandler(service, _validate_invoice).post_batch(scope, transport, body)


def _reconcile(rig: BatchRig) -> bool:
    reconciler = AdmissionReconciler(
        rig.store, rig.objects, rig.clock, MemoryFaultInjector(), observer=rig.observer
    )
    return reconciler.reconcile(admission_state_key(rig.request.admission_key), SCOPE.environment)


def _imports(rig: BatchRig, identifier: str) -> tuple[StateItem, ...]:
    return rig.store.query_strong(
        StateRange(f"BATCH#{identifier}", "INTENT#", "INTENT#~"), limit=2
    ).items


def _assert_active(rig: BatchRig, identifier: str) -> None:
    owner = rig.request.admission_key
    admission = rig.store.get_strong(admission_state_key(owner))
    reference = rig.store.get_strong(REFERENCE)
    header = rig.store.get_strong(batch_header_key(identifier))
    transport = rig.store.get_strong(StateKey(f"IDEM#{owner}", "REQUEST"))
    assert admission is not None and admission.attributes["state"] == "ACTIVE"
    assert reference is not None and reference.attributes["state"] == "ACTIVE"
    assert reference.attributes["ownerAdmissionKey"] == owner
    assert header is not None and header.attributes["fiscalStatus"] == "ACCEPTED"
    assert transport is not None and transport.attributes["resourceId"] == identifier
    (intent,) = _imports(rig, identifier)
    assert intent.attributes["operation"] == "IMPORT"
    assert intent.attributes["state"] == "PENDING" and intent.attributes["revision"] == 1
    assert intent.attributes["resourceId"] == identifier
    assert rig.store.get_strong(BUSINESS_KEY) is None
    assert not rig.store.query_strong(FEED_EVENTS, limit=1).items
    queue = MemoryQueue()
    publisher = OutboxPublisher(
        rig.store,
        queue,
        rig.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=rig.observer,
    )
    assert not publisher.publish_pending(intent.key, SCOPE.environment)
    assert not queue.messages()


@pytest.mark.arch("§3")
@pytest.mark.arch("§4.1")
@pytest.mark.arch("§6.1")
def test_batch_route_confirms_one_import_without_advancing_feed() -> None:
    rig = BatchRig()
    head = StateItem(FEED_HEAD, {"lastSeq": 42})
    rig.store.transact((StatePut(head),))
    security = SecurityRig(AcceptanceStores(rig.store, rig.objects))
    security.invoice.handle.side_effect = InvoiceHandler(rig.service(), _validate_invoice).handle
    event = security.event("POST", ROUTE)
    event.update(body=BATCH_BODY, headers={"Idempotency-Key": TRANSPORT})

    accepted = security.handler.handle(event)

    decision = rig.journal.decision(SCOPE.target, rig.request.admission_key)
    assert decision is not None and decision.outcome == DecisionOutcome.COMMITTED
    identifier = decision.document_id
    assert identifier and accepted.status_code == 202
    assert json.loads(accepted.body) == {"id": identifier, "fiscalStatus": "ACCEPTED"}
    assert accepted.headers["Location"] == f"/v1/batches/{identifier}"
    _assert_active(rig, identifier)
    assert rig.store.get_strong(FEED_HEAD) == head


@pytest.mark.arch("§6")
@pytest.mark.parametrize(
    ("body", "status"),
    [
        (BATCH_BODY.replace('"01"', '"04"'), 422),
        (BATCH_BODY.replace('"01"', '"99"'), 400),
        (BATCH_BODY.replace("daily", "día") + " " * (INLINE_MAX_BYTES - len(BATCH_BODY) + 2), 400),
    ],
    ids=["disabled", "unknown", "oversized"],
)
def test_batch_route_rejects_invalid_input_before_anchor(body: str, status: int) -> None:
    rig = BatchRig()
    assert _post(rig.service(), body=body).status_code == status
    assert rig.journal.anchor(SCOPE.target, rig.request.admission_key) is None


@pytest.mark.arch("§4.1 P-02(b)")
@pytest.mark.arch("§7.1")
def test_batch_activation_race_after_lost_response(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = BatchRig()
    with pytest.raises(InjectedFault):
        _post(rig.service(AFTER_COMMIT))
    decision = rig.journal.decision(SCOPE.target, rig.request.admission_key)
    assert decision is not None and decision.document_id
    identifier = decision.document_id
    assert not _imports(rig, identifier)
    activator = AdmissionActivator(
        AdmissionState(rig.store, rig.observer), rig.journal, MemoryFaultInjector()
    )
    transact = rig.store.transact
    rig.clock.advance(DEADLINE)

    def compete(operations: tuple[StateOperation, ...]) -> None:
        monkeypatch.setattr(rig.store, "transact", transact)
        assert len(operations) == 5
        assert _reconcile(rig)
        transact(operations)

    monkeypatch.setattr(rig.store, "transact", compete)
    assert not activator.activate(admission_state_key(rig.request.admission_key), SCOPE.environment)
    _assert_active(rig, identifier)
    replay = _post(rig.service())
    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    assert replay.headers["Location"] == f"/v1/batches/{identifier}"
    assert rig.journal.decision(SCOPE.target, rig.request.admission_key) == decision
    assert len(_imports(rig, identifier)) == 1


@pytest.mark.arch("§4.1 P-02(c)")
@pytest.mark.arch("§6.2")
def test_batch_loser_replays_winner_without_activating_own_anchor() -> None:
    rig = BatchRig()
    loser = rig.interrupt(AFTER_ANCHOR)
    with pytest.raises(InjectedFault):
        _post(rig.service(AFTER_RESERVATION), "winner")
    pending = _post(rig.service())
    assert pending.status_code == 409 and pending.headers["Retry-After"] == "1"
    winner = _post(rig.service(), "winner")
    replay = _post(rig.service())
    assert replay.status_code == winner.status_code == 202
    assert replay.headers["Idempotent-Replay"] == "true"
    assert winner.headers["Location"] == replay.headers["Location"]
    decision = rig.journal.decision(SCOPE.target, rig.request.admission_key)
    assert decision is not None and decision.outcome == DecisionOutcome.SUPERSEDED
    assert not _imports(rig, loser)
    assert not _reconcile(rig)


@pytest.mark.arch("§4.1")
def test_batch_abandonment_expires_reservation_without_commit() -> None:
    rig = BatchRig()
    identifier = rig.interrupt(AFTER_RESERVATION)
    rig.clock.advance(DEADLINE + timedelta(milliseconds=1))
    assert _post(rig.service()).status_code == 409
    assert rig.journal.decision(SCOPE.target, rig.request.admission_key) is None
    assert _reconcile(rig)
    header = rig.store.get_strong(batch_header_key(identifier))
    assert header is not None and header.attributes["fiscalStatus"] == "ABANDONED"
    assert rig.store.get_strong(REFERENCE) is None and not _imports(rig, identifier)
    assert json.loads(_post(rig.service()).body) == {"code": "ADMISSION_ABANDONED"}
    assert _post(rig.service(), "replacement").status_code == 202


@pytest.mark.arch("§4.1")
@pytest.mark.arch("§6.2")
def test_batch_owner_change_blocks_commit_and_release(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = BatchRig()
    faults = MemoryFaultInjector()
    service = AdmissionService(rig.objects, rig.store, rig.clock, faults, observer=rig.observer)

    def change_owner(point: FaultPoint) -> None:
        if point == AFTER_RESERVATION:
            original = rig.store.get_strong(REFERENCE)
            assert original is not None
            updated = StateItem(REFERENCE, {**original.attributes, "ownerAdmissionKey": "another"})
            rig.store.transact((StatePut(updated),))

    monkeypatch.setattr(faults, "hit", change_owner)
    assert _post(service).status_code == 409
    assert rig.journal.decision(SCOPE.target, rig.request.admission_key) is None
    rig.clock.advance(DEADLINE)
    assert not _reconcile(rig)
    current = rig.store.get_strong(REFERENCE)
    assert current is not None and current.attributes["ownerAdmissionKey"] == "another"
