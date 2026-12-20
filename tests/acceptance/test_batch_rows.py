import json
from datetime import timedelta
from threading import Event
from unittest.mock import Mock, patch

import pytest

from invoicing.application.admission.admission_error import (
    DOCUMENT_TOO_LARGE,
    IN_PROGRESS,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_reconciler import AdmissionReconciler
from invoicing.application.admission.admission_records import (
    admission_state_key,
    batch_header_key,
    document_header_key,
)
from invoicing.application.admission.admission_service import AFTER_RESERVATION, AdmissionService
from invoicing.application.admission.batch_capacity import OPEN_BATCHES, PENDING_ROWS, capacity_key
from invoicing.application.admission.manifest_admission import manifest_reference
from invoicing.application.batch_counters import counts, move_row
from invoicing.application.batches.batch_lifecycle import BatchLifecycle
from invoicing.application.batches.batch_materializer import BatchMaterializer
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from tests.acceptance.multi_issuer_load import BatchSample, import_all
from tests.acceptance.test_invoice_admission import (
    BODY,
    BUSINESS_KEY,
    FEED_HEAD,
    SCOPE,
    _assert_feed,
    _client,
    _validate_invoice,
)
from tests.fakes.batch_operations import post_batch
from tests.fakes.batch_rig import TRANSPORT, BatchRig
from tests.fakes.import_rig import ImportRig
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector

pytestmark = pytest.mark.arch("§4.1 §6.1 §6.2 §7.1 §8")


def materialize(rig: ImportRig) -> None:
    assert rig.publisher.publish_pending(rig.intent().key, SCOPE.environment)
    effects = BatchMaterializer(rig.service(), SCOPE).effects
    assert (
        rig.worker.process(rig.intent(), SCOPE.target, lambda: 180_000, effects)
        == OutboxEffectOutcome.APPLIED
    )


@pytest.mark.parametrize("first", ["batch", "individual", "conflict"])
def test_batch_row_and_individual_route_share_external_id(first: str) -> None:
    rig = ImportRig()
    client = _client(rig.objects, rig.store, MemoryFaultInjector(), rig.clock)
    changed = BODY.replace("SERVICE", "DIFFERENT")
    identifier = row_document_id(rig.batch_id, 1)
    if first != "batch":
        accepted = client.post(SCOPE, "initial", changed if first == "conflict" else BODY)
        assert accepted.status_code == 202
        identifier = json.loads(accepted.body)["id"]
    materialize(rig)
    _assert_feed(rig.store, (identifier, row_document_id(rig.batch_id, 2)))
    snapshot = rig.store.get_strong(StateKey(FEED_HEAD.partition_key, f"DOC#{identifier}"))
    assert snapshot and snapshot.attributes["seq"] == 1
    reference = rig.store.get_strong(BUSINESS_KEY)
    assert reference and reference.attributes["state"] == "ACTIVE"
    row = rig.store.get_strong(StateKey(f"BATCH#{rig.batch_id}", "ITEM#00001"))
    assert row
    if first == "batch":
        assert reference.attributes["ownerAdmissionKey"] == rig.request.admission_key
        replay = client.post(SCOPE, "replay", BODY)
        assert replay.status_code == 202 and json.loads(replay.body)["id"] == identifier
        assert client.post(SCOPE, "changed", changed).status_code == 409
        return
    assert rig.store.get_strong(document_header_key(row_document_id(rig.batch_id, 1))) is None
    if first == "individual":
        assert (
            row.attributes["rowState"] == "DUPLICATE"
            and row.attributes["existingDocumentId"] == identifier
        )
        return
    assert (
        row.attributes["rowState"] == "REJECTED"
        and row.attributes["errorCode"] == "BUSINESS_KEY_CONFLICT"
    )


def test_counter_transitions_reject_a_stale_writer_and_keep_first_close() -> None:
    rig = ImportRig()
    materialize(rig)
    assert counts(rig.store, rig.batch_id) == {"ACCEPTED": 2}
    first = rig.store.get_strong(document_header_key(row_document_id(rig.batch_id, 1)))
    second = rig.store.get_strong(document_header_key(row_document_id(rig.batch_id, 2)))
    assert first and second
    writes = move_row(rig.store, first, "NOT_AUTHORIZED")
    rig.store.transact(writes)
    with pytest.raises(PreconditionFailed):
        rig.store.transact(writes)
    lifecycle = BatchLifecycle(rig.store, rig.objects, rig.clock)
    key = batch_header_key(rig.batch_id)
    rig.clock.advance(timedelta(minutes=5))
    assert lifecycle.reconcile(key, SCOPE.environment)
    header = rig.store.get_strong(key)
    assert header and "closedAt" not in header.attributes
    rig.store.transact(move_row(rig.store, second, "AUTHORIZED"))
    rig.clock.advance(timedelta(minutes=5))
    assert lifecycle.reconcile(key, SCOPE.environment)
    closed = rig.store.get_strong(key)
    assert closed and closed.attributes["closedAt"] == rig.clock.now().isoformat()
    rig.store.transact(move_row(rig.store, first, "NUMBER_CLAIMED"))
    assert counts(rig.store, rig.batch_id)["NOT_AUTHORIZED"] == 0
    assert counts(rig.store, rig.batch_id)["NUMBER_CLAIMED"] == 1
    assert not lifecycle.reconcile(key, SCOPE.environment) and rig.store.get_strong(key) == closed


def test_open_manifest_renews_and_closes_once_after_last_checkpoint() -> None:
    rig = ManifestRig()
    batch = json.loads(rig.handler.post_batch(SCOPE, TRANSPORT, rig.body).body)["id"]
    key = batch_header_key(batch)
    lifecycle = BatchLifecycle(rig.store, rig.objects, rig.clock)
    pinned = manifest_reference(rig.anchor())
    rig.clock.advance(timedelta(days=80))
    assert lifecycle.reconcile(key, SCOPE.environment)
    assert rig.objects.retention[pinned] == rig.clock.now() + timedelta(days=90)
    assert not lifecycle.reconcile(key, SCOPE.environment)
    terminal = StateKey(key.partition_key, "COUNTER#01#AUTHORIZED")
    rig.store.transact((StatePatch(terminal, StateChanges(assign={"count": 2})),))
    rig.clock.advance(timedelta(days=1))
    assert lifecycle.reconcile(key, SCOPE.environment)
    header = rig.store.get_strong(key)
    assert header and "closedAt" not in header.attributes
    rig.store.transact((StatePatch(key, StateChanges(assign={"importedThrough": 2})),))
    rig.clock.advance(timedelta(days=1))
    assert lifecycle.reconcile(key, SCOPE.environment)
    assert rig.objects.retention[pinned] == rig.clock.now() + timedelta(days=90)
    assert not lifecycle.reconcile(key, SCOPE.environment)


@pytest.mark.parametrize(
    "failure", [AdmissionError(DOCUMENT_TOO_LARGE), SigningError(SigningErrorCode.INVALID_INVOICE)]
)
def test_batch_validation_failure_stops_before_number_and_feed(
    failure: AdmissionError | SigningError,
) -> None:
    rig = ImportRig()
    service = AdmissionService(
        rig.objects,
        rig.store,
        rig.clock,
        MemoryFaultInjector(),
        observer=rig.observer,
        validate_size=Mock(side_effect=failure),
    )
    assert rig.publisher.publish_pending(rig.intent().key, SCOPE.environment)
    effects = BatchMaterializer(service, SCOPE).effects
    assert (
        rig.worker.process(rig.intent(), SCOPE.target, lambda: 180_000, effects)
        == OutboxEffectOutcome.APPLIED
    )
    assert counts(rig.store, rig.batch_id) == {"REJECTED": 2}
    row = rig.store.get_strong(StateKey(f"BATCH#{rig.batch_id}", "ITEM#00001"))
    assert row and row.attributes["errorCode"] == failure.code
    assert rig.store.get_strong(BUSINESS_KEY) is None
    assert rig.store.get_strong(FEED_HEAD) is None
    assert rig.store.get_strong(document_header_key(row_document_id(rig.batch_id, 1))) is None


def test_row_move_rejects_a_header_bound_to_another_row() -> None:
    rig = ImportRig()
    materialize(rig)
    first = rig.store.get_strong(document_header_key(row_document_id(rig.batch_id, 1)))
    assert first
    row = StateKey(f"BATCH#{rig.batch_id}", "ITEM#00001")
    other = row_document_id(rig.batch_id, 2)
    rig.store.transact((StatePatch(row, StateChanges(assign={"documentId": other})),))
    with pytest.raises(PreconditionFailed):
        rig.store.transact(move_row(rig.store, first, "AUTHORIZED"))
    assert counts(rig.store, rig.batch_id) == {"ACCEPTED": 2}


@pytest.mark.arch("§1.1 §7.5")
def test_batch_lifecycle_ignores_another_environment() -> None:
    rig = ImportRig()
    key = batch_header_key(rig.batch_id)
    before = rig.store.get_strong(key)
    assert before
    rig.clock.advance(timedelta(minutes=5))
    lifecycle = BatchLifecycle(rig.store, rig.objects, rig.clock)
    with patch.object(rig.store, "transact", wraps=rig.store.transact) as transact:
        assert not lifecycle.reconcile(key, FiscalEnvironment.PRODUCTION)
        transact.assert_not_called()
    assert rig.store.get_strong(key) == before


def test_row_payload_rejects_a_header_with_another_position() -> None:
    rig = ImportRig()
    materialize(rig)
    identifier = row_document_id(rig.batch_id, 1)
    key = document_header_key(identifier)
    rig.store.transact((StatePatch(key, StateChanges(assign={"batchPosition": 2})),))
    header = rig.store.get_strong(key)
    assert header
    with pytest.raises(AdmissionError) as failure:
        rig.journal.payload(SCOPE.target, rig.request.admission_key, identifier, header=header)
    assert failure.value.code == UNAVAILABLE


def _resolve_individual(rig: ImportRig, abandon: bool) -> str | None:
    if not abandon:
        client = _client(rig.objects, rig.store, MemoryFaultInjector(), rig.clock)
        accepted = client.post(SCOPE, "initial", BODY)
        assert accepted.status_code == 202
        return str(json.loads(accepted.body)["id"])
    reservation = rig.store.get_strong(BUSINESS_KEY)
    assert reservation
    owner = str(reservation.attributes["ownerAdmissionKey"])
    rig.clock.advance(timedelta(minutes=16))
    reconciler = AdmissionReconciler(
        rig.store, rig.objects, rig.clock, MemoryFaultInjector(), observer=rig.observer
    )
    assert reconciler.reconcile(admission_state_key(owner), SCOPE.environment)
    return None


@pytest.mark.parametrize("abandon", [True, False], ids=["abandoned", "confirmed"])
def test_batch_row_waits_for_a_pending_individual_reservation(abandon: bool) -> None:
    rig = ImportRig()
    faults = MemoryFaultInjector(frozenset({AFTER_RESERVATION}))
    with pytest.raises(InjectedFault):
        _client(rig.objects, rig.store, faults, rig.clock).post(SCOPE, "initial", BODY)
    assert rig.publisher.publish_pending(rig.intent().key, SCOPE.environment)
    effects = BatchMaterializer(rig.service(), SCOPE).effects
    with pytest.raises(AdmissionError, match=IN_PROGRESS):
        rig.worker.process(rig.intent(), SCOPE.target, lambda: 180_000, effects)
    key = StateKey(f"BATCH#{rig.batch_id}", "ITEM#00001")
    assert rig.store.get_strong(key) is None and rig.position() == 0
    assert rig.intent().state == IntentStatus.PUBLISHED
    existing = _resolve_individual(rig, abandon)
    assert (
        rig.worker.process(rig.intent(), SCOPE.target, lambda: 180_000, effects)
        == OutboxEffectOutcome.APPLIED
    )
    row = rig.store.get_strong(key)
    assert row
    if existing is not None:
        assert row.attributes["rowState"] == "DUPLICATE"
        assert row.attributes["existingDocumentId"] == existing
        return
    assert row.attributes["rowState"] == "ACCEPTED"
    reference = rig.store.get_strong(BUSINESS_KEY)
    assert reference and reference.attributes["ownerAdmissionKey"] == rig.request.admission_key
    assert reference.attributes["resourceId"] == row.attributes["documentId"]


def test_reopening_one_batch_row_restores_pressure_without_reopening_the_closed_batch() -> None:
    rig = BatchRig()
    rig.enable_capacity(SCOPE, rows=2, batches=1)
    accepted = post_batch(rig.service())
    batch = json.loads(accepted.body)["id"]
    assert (
        InvoiceHandler(rig.service(), _validate_invoice).post(SCOPE, "sale", BODY).status_code
        == 202
    )
    import_all(rig, (BatchSample(SCOPE, 0, batch, 0, 0),), Event())
    ledger = capacity_key(SCOPE.target)
    remaining = rig.store.get_strong(ledger)
    assert remaining and remaining.attributes[PENDING_ROWS] == 1
    second = rig.store.get_strong(document_header_key(row_document_id(batch, 2)))
    assert second
    rig.store.transact(move_row(rig.store, second, "NOT_AUTHORIZED"))
    rig.clock.advance(timedelta(minutes=5))
    assert BatchLifecycle(rig.store, rig.objects, rig.clock).reconcile(
        batch_header_key(batch), SCOPE.environment
    )
    released = rig.store.get_strong(ledger)
    assert released and released.attributes[PENDING_ROWS] == released.attributes[OPEN_BATCHES] == 0
    rig.store.transact(move_row(rig.store, second, "NUMBER_CLAIMED"))
    reopened = rig.store.get_strong(ledger)
    assert (
        reopened
        and reopened.attributes[PENDING_ROWS] == 1
        and reopened.attributes[OPEN_BATCHES] == 0
    )
