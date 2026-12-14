import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_error import AdmissionError
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import admission_state_key, batch_header_key
from invoicing.application.admission.admission_service import (
    AFTER_ANCHOR,
    AFTER_RESERVATION,
    AdmissionService,
)
from invoicing.application.admission.batch_request import BatchRequest
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateOperation
from tests.acceptance.test_invoice_admission import BODY, BUSINESS_KEY, FEED_HEAD, SCOPE
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

TRANSPORT = "transport-batch"
REFERENCE = StateKey("ISSUER#issuer-test#CERTIFICATION", "BATCHREF#daily")
BATCH_BODY = json.dumps(
    {
        "documentType": "01",
        "batchExternalId": "daily",
        "rows": [json.loads(BODY), {**json.loads(BODY), "externalId": "second", "estab": "002"}],
    }
)


class BatchRig:
    def __init__(self) -> None:
        self.clock = MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))
        self.store = MemoryStateStore()
        self.objects = MemoryObjectStore()
        self.journal = AdmissionJournal(self.objects)
        self.request = BatchRequest.from_payload(SCOPE, TRANSPORT, json.loads(BATCH_BODY), None)
        self.observer = RecordingTransitionObserver()

    def service(self, *points: FaultPoint) -> AdmissionService:
        return AdmissionService(
            self.objects,
            self.store,
            self.clock,
            MemoryFaultInjector(frozenset(points)),
            observer=self.observer,
        )

    def interrupt(self, point: FaultPoint) -> str:
        with pytest.raises(InjectedFault):
            self.service(point).reserve(self.request)
        anchor = self.journal.anchor(SCOPE.target, self.request.admission_key)
        assert anchor is not None
        return anchor.document_id


@pytest.mark.arch("§4.1 P-02(a)")
@pytest.mark.arch("§7.5")
@pytest.mark.parametrize("point", [AFTER_ANCHOR, AFTER_RESERVATION])
def test_batch_reservation_resumes_original_anchor(point: FaultPoint) -> None:
    rig = BatchRig()
    identifier = rig.interrupt(point)
    request = rig.request
    path = f"admissions/{SCOPE.environment}/{SCOPE.issuer_id}/{request.admission_key}/anchor.json"
    original = rig.objects.get(path)
    assert original is not None and original.tags == {"confirmed": "false"}
    anchored = json.loads(original.content)
    assert anchored["operation"] == "BATCH" and anchored["businessKey"] == "daily"
    assert anchored["clientId"] == SCOPE.client_id and anchored["activationGeneration"] == 7
    assert anchored["fiscalEnvironment"] == SCOPE.environment
    assert [row["externalId"] for row in anchored["payload"]["rows"]] == ["sale-test", "second"]
    assert (rig.store.get_strong(REFERENCE) is None) == (point == AFTER_ANCHOR)

    resumed = rig.service().reserve(replace(request, scope=replace(SCOPE, activation_generation=8)))

    assert isinstance(resumed, tuple) and resumed[0].document_id == identifier
    assert resumed[1] == BusinessReservation(
        request.admission_key, identifier, request.digest, ReservationState.RESERVED
    )
    assert rig.objects.get(path) == original
    assert rig.journal.decision(SCOPE.target, request.admission_key) is None
    _assert_pending(rig, identifier)


def _assert_pending(rig: BatchRig, identifier: str) -> None:
    admission = rig.store.get_strong(admission_state_key(rig.request.admission_key))
    assert admission is not None and admission.attributes["state"] == "PENDING"
    assert admission.attributes["resourceId"] == identifier
    reference = rig.store.get_strong(REFERENCE)
    assert reference is not None and reference.attributes == {
        "ownerAdmissionKey": rig.request.admission_key,
        "resourceId": identifier,
        "state": "RESERVED",
        "payloadHash": rig.request.digest,
    }
    header = rig.store.get_strong(batch_header_key(identifier))
    assert header is not None and "expiresAt" not in header.attributes
    assert header.attributes["fiscalStatus"] == "ADMISSION_PENDING"
    assert header.attributes["clientId"] == SCOPE.client_id
    assert header.attributes["activationGeneration"] == 7
    assert header.attributes["fiscalEnvironment"] == SCOPE.environment
    assert header.attributes["rowCount"] == 2 and header.attributes["importedThrough"] == 0
    assert rig.store.get_strong(BUSINESS_KEY) is None
    assert rig.store.get_strong(FEED_HEAD) is None
    assert rig.store.get_strong(StateKey(f"IDEM#{rig.request.admission_key}", "REQUEST")) is None
    assert not rig.store.query_strong(
        StateRange(f"BATCH#{identifier}", "INTENT#", "INTENT#~"), limit=1
    ).items


@pytest.mark.arch("§6.2 P-02(c)")
@pytest.mark.arch("§7.1")
def test_batch_reservation_supersedes_losing_anchor(monkeypatch: pytest.MonkeyPatch) -> None:
    rig = BatchRig()
    loser = rig.interrupt(AFTER_ANCHOR)
    contender = rig.request
    rig.request = BatchRequest.from_payload(SCOPE, "winner", json.loads(BATCH_BODY), None)
    transact = rig.store.transact

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        monkeypatch.setattr(rig.store, "transact", transact)
        rig.interrupt(AFTER_RESERVATION)
        transact(operations)

    monkeypatch.setattr(rig.store, "transact", interleave)
    rejected = rig.service().reserve(contender)

    anchor = rig.journal.anchor(SCOPE.target, rig.request.admission_key)
    assert anchor is not None and anchor.document_id != loser
    winner = anchor.document_id
    assert isinstance(rejected, tuple)
    assert rejected[1] == AdmissionDecision(DecisionOutcome.SUPERSEDED, winner)
    assert rig.journal.decision(SCOPE.target, contender.admission_key) == rejected[1]
    assert rig.store.get_strong(batch_header_key(loser)) is None
    assert rig.store.get_strong(admission_state_key(contender.admission_key)) is None
    _assert_pending(rig, winner)


@pytest.mark.arch("§6.2")
def test_batch_reservation_prevents_redirecting_transport_to_another_reference() -> None:
    rig = BatchRig()
    rig.interrupt(AFTER_ANCHOR)
    changed = BatchRequest.from_payload(
        SCOPE, TRANSPORT, {**json.loads(BATCH_BODY), "batchExternalId": "weekly"}, None
    )
    with pytest.raises(AdmissionError, match="IDEMPOTENCY_KEY_REUSED"):
        rig.service().reserve(changed)
    assert rig.store.get_strong(changed.reservation_key) is None
