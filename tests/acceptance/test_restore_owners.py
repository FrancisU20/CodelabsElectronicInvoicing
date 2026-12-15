from datetime import timedelta
from json import loads

import pytest

from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_journal import admission_prefix
from invoicing.application.admission.admission_reconciler import AdmissionReconciler
from invoicing.application.admission.admission_records import (
    admission_state_key,
    batch_header_key,
    document_header_key,
)
from invoicing.application.admission.admission_request import AdmissionRequest
from invoicing.application.admission.admission_service import AFTER_RESERVATION
from invoicing.application.admission.admission_state import ADMISSION_TIMEOUT
from invoicing.application.admission.batch_request import BatchRequest
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.restore.admission_discovery import AdmissionDiscovery
from invoicing.application.restore.restore_admissions import RestoreAdmissions
from invoicing.application.series.series_counter import SeriesCounter
from invoicing.application.series.turn_receipt import TurnReceipt
from invoicing.domain.batch_row import row_document_id
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation
from tests.acceptance.test_invoice_admission import BODY, SCOPE
from tests.acceptance.test_restore_admissions import PROFILE, _import, _recover
from tests.acceptance.test_restore_orchestrator import RUN
from tests.acceptance.test_series_turn import CUT, SERIES, SeriesTestRig
from tests.fakes.batch_rig import BATCH_BODY, TRANSPORT
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_state_store import MemoryStateStore
from tests.integration.acceptance_stores import AcceptanceStores

pytestmark = pytest.mark.arch("§4.1 §6.2 §7.2 §7.4 §17 P-02(e)")
WINNER = "transport-winner"


def _replace_owner(
    rig: ManifestRig, channel: str
) -> tuple[AdmissionRequest, AdmissionRequest, str]:
    def admit(transport: str, *, fail: bool = False) -> str:
        service = rig.service(AFTER_RESERVATION) if fail else rig.service()
        if channel == "invoice":
            invoice = InvoiceRequest.from_payload(SCOPE, transport, loads(BODY))
            return service.admit(invoice).document_id
        body = rig.body if channel == "manifest" else BATCH_BODY
        return service.admit_batch(SCOPE, transport, loads(body)).document_id

    rig.store.transact((StatePut(PROFILE),))
    with pytest.raises(InjectedFault):
        admit(TRANSPORT, fail=True)
    pending = rig.store.snapshot()
    owner = _request(channel, TRANSPORT)
    rig.clock.advance(ADMISSION_TIMEOUT)
    reconciler = AdmissionReconciler(
        rig.store, rig.objects, rig.clock, MemoryFaultInjector(), observer=rig.observer
    )
    assert reconciler.reconcile(admission_state_key(owner.admission_key), SCOPE.environment)
    winner = admit(WINNER)
    rig.store = MemoryStateStore()
    rig.store.transact(tuple(map(StatePut, pending)))
    return owner, _request(channel, WINNER), winner


def _request(channel: str, transport: str) -> AdmissionRequest:
    if channel == "invoice":
        return InvoiceRequest.from_payload(SCOPE, transport, loads(BODY))
    return BatchRequest.from_payload(SCOPE, transport, loads(BATCH_BODY), None)


@pytest.mark.parametrize("channel", ["invoice", "inline", "manifest"])
def test_restore_activates_the_committed_winner_after_abandonment(channel: str) -> None:
    rig = ManifestRig()
    owner, winner, identifier = _replace_owner(rig, channel)
    point = rig.clock.now() - ADMISSION_TIMEOUT + timedelta(seconds=1)
    restore = _recover(rig, point=point)
    discovery = AdmissionDiscovery(rig.objects, restore.run)
    verify = RestoreAdmissions(rig.store, rig.objects, rig.observer).verify_owner
    assert discovery.verify_owners(restore, verify) == 1
    former = rig.store.get_strong(admission_state_key(owner.admission_key))
    assert former and former.attributes["state"] == "ABANDONED"
    reservation = rig.store.get_strong(owner.reservation_key)
    assert reservation and reservation.attributes["ownerAdmissionKey"] == winner.admission_key
    assert reservation.attributes["resourceId"] == identifier
    assert reservation.attributes["state"] == "ACTIVE"
    header_key = document_header_key if channel == "invoice" else batch_header_key
    old = rig.store.get_strong(header_key(str(former.attributes["resourceId"])))
    assert old and old.attributes["fiscalStatus"] == "ABANDONED"
    (intent,) = (
        record for record in rig.store.snapshot() if record.key.sort_key.startswith("INTENT#")
    )
    assert intent.key.partition_key == header_key(identifier).partition_key
    if channel != "invoice":
        _import(rig, identifier)
        identifier = row_document_id(identifier, 1)
    _advance_once(rig, identifier)


def _advance_once(rig: ManifestRig, identifier: str) -> None:
    series = SeriesTestRig(AcceptanceStores(rig.store, rig.objects))
    assert series.initializer.execute(SERIES, CUT)
    document = series.turns.load(DocumentProgress(SCOPE.target, identifier, 1))
    effect = series.turns.prepare(document)
    assert effect.retry_at is None and effect.operations
    rig.store.transact(effect.operations)
    counter = rig.store.get_strong(SERIES.counter)
    assert counter
    held = SeriesCounter.read(counter)
    assert held.document_id == identifier and held.attempt_id
    receipt = TurnReceipt(SERIES, held.attempt_id, held.version, ReceptionStatus.RECEIVED)
    assert series.release.execute(receipt)
    assert not series.release.execute(receipt)
    assert series.attributes(SERIES.counter)["nextToDispatch"] == CUT.sequential + 2


def test_restore_preserves_superseded_owner_decision() -> None:
    rig = ManifestRig()
    previous, _, identifier = _replace_owner(rig, "inline")
    key = previous.admission_key
    rig.objects.mark_deleted(f"{admission_prefix(SCOPE.target, key)}/decision.json")
    rig.journal.record(
        SCOPE.target,
        key,
        AdmissionDecision(DecisionOutcome.SUPERSEDED, identifier, decided_at=rig.clock.now()),
    )
    _recover(rig)
    former = rig.store.get_strong(admission_state_key(key))
    assert former and former.attributes["state"] == "SUPERSEDED"
    reservation = rig.store.get_strong(previous.reservation_key)
    assert reservation and reservation.attributes["resourceId"] == identifier


@pytest.mark.parametrize("committed", [True, False], ids=["double-commit", "missing"])
def test_restore_blocks_when_the_owner_cannot_be_released(committed: bool) -> None:
    rig = ManifestRig()
    previous, _, _ = _replace_owner(rig, "inline")
    key = previous.admission_key
    rig.objects.mark_deleted(f"{admission_prefix(SCOPE.target, key)}/decision.json")
    if committed:
        anchor = rig.journal.anchor(SCOPE.target, key)
        assert anchor
        prior = rig.clock.now() - ADMISSION_TIMEOUT
        rig.journal.record(
            SCOPE.target,
            key,
            AdmissionDecision(DecisionOutcome.COMMITTED, anchor.document_id, anchor.digest, prior),
        )
    before = rig.store.snapshot()
    with pytest.raises(ValueError, match="Unresolved admission owner"):
        _recover(rig)
    assert rig.store.snapshot() == before
    assert rig.objects.get(f"{RUN.prefix}{SCOPE.issuer_id}/cursor.json") is None


@pytest.mark.parametrize(("field", "value"), [("ownerAdmissionKey", "third"), ("state", "ACTIVE")])
def test_restore_release_is_conditional_at_write_time(
    field: str, value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = ManifestRig()
    previous, _, _ = _replace_owner(rig, "inline")
    transact = rig.store.transact

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        if any(isinstance(operation, StateDelete) for operation in operations):
            reference = rig.store.get_strong(previous.reservation_key)
            assert reference
            reference.attributes[field] = value
            transact((StatePut(reference),))
        transact(operations)

    monkeypatch.setattr(rig.store, "transact", interleave)
    with pytest.raises(PreconditionFailed):
        _recover(rig)
    remaining = rig.store.get_strong(previous.reservation_key)
    assert remaining and remaining.attributes[field] == value
    blocked = rig.store.get_strong(admission_state_key(previous.admission_key))
    assert blocked and blocked.attributes["state"] == "PENDING"


def test_restore_owners_gate_rechecks_the_winner_without_repairing_it() -> None:
    rig = ManifestRig()
    previous, _, _ = _replace_owner(rig, "inline")
    restore = _recover(rig)
    reservation = rig.store.get_strong(previous.reservation_key)
    assert reservation
    reservation.attributes["ownerAdmissionKey"] = previous.admission_key
    rig.store.transact((StatePut(reservation),))
    before = rig.store.snapshot()
    verify = RestoreAdmissions(rig.store, rig.objects, rig.observer).verify_owner
    discovery = AdmissionDiscovery(rig.objects, restore.run)
    with pytest.raises(ValueError, match="Incompatible restored reservation"):
        discovery.verify_owners(restore, verify)
    assert rig.store.snapshot() == before
    assert rig.objects.get(RUN.prefix + "owners/completed.json") is None
