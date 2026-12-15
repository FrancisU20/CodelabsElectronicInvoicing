import json
from dataclasses import replace
from datetime import timedelta

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.batches.batch_importer import BEFORE_CHECKPOINT, BatchImporter
from invoicing.application.batches.batch_materializer import BatchMaterializer
from invoicing.application.batches.batch_source import BatchSource
from invoicing.application.dispatch.dispatch_invoice import AFTER_WAITING_SLOT
from invoicing.application.dispatch.dispatch_settings import R1_DELAY, RECEIVE_OPERATION
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.series.gap_resolution import GapResolution
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_turns import ORDER_HOLD_MAX
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.dispatch.attempt_phase import AttemptPhase
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.services.transport_failure import TransportFailure
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_key import StateKey
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_invoice_correction import _correct, _revision_intent
from tests.acceptance.test_series_turn import CUT, SERIES
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.fakes.authorized_document import authorize_received as _authorize_received
from tests.fakes.batch_operations import import_intents, post_batch
from tests.fakes.bulk_dispatch import FIRST, LAST, advance_bulk, assert_bulk_window, import_batch
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.signing_identity import generate_identity as _generate_identity
from tests.fakes.soap_receiver import attempt_evidence, attempt_id, reception_sequence
from tests.integration.acceptance_stores import AcceptanceStores

pytestmark = pytest.mark.arch("§7.1 §7.2 §7.3 §8 §17 P-14")
CONTROL = replace(SERIES, establishment="002")
RECEIVED = SriReception(ReceptionStatus.RECEIVED)


def _mixed(*rows: str, interrupt: bool = False) -> tuple[SigningTestRig, ManifestRig, OutboxIntent]:
    batch = ManifestRig("\n".join((FIRST, *rows)).encode())
    accepted = post_batch(batch.service(), body=batch.body)
    (stored,) = import_intents(batch, json.loads(accepted.body)["id"])
    intent = OutboxIntent.read(stored, SCOPE.environment)
    assert intent
    rig = SigningTestRig(_generate_identity(), AcceptanceStores(batch.store, batch.objects))
    rig.series.initializer.execute(CONTROL, CUT)
    if interrupt:
        fault = MemoryFaultInjector(frozenset({BEFORE_CHECKPOINT}))
        with pytest.raises(InjectedFault):
            import_batch(batch, intent, rig, fault)
    else:
        import_batch(batch, intent, rig)
    rig.use_worker(MemoryFaultInjector())
    return rig, batch, intent


def _dispatch_key(rig: SigningTestRig, document: str) -> StateKey:
    advance_bulk(rig, document)
    advance_bulk(rig, document)
    (dispatch,) = tuple(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["state"] == IntentStatus.PENDING
        and rig.series.attributes(key)["operation"] == INVOICE_OPERATION
    )
    assert rig.series.outbox.publish_pending(dispatch, SCOPE.environment)
    return dispatch


def _control(rig: SigningTestRig, intent: OutboxIntent) -> None:
    rig.series.clock.advance(timedelta(seconds=1))
    receiver = reception_sequence(rig, RECEIVED)
    document = row_document_id(intent.message.resource_id, 1)
    tuple(map(lambda stage: advance_bulk(rig, document), range(3)))
    receiver.receive.assert_called_once()
    assert_bulk_window(rig, RECEIVE_OPERATION)
    assert rig.series.attributes(CONTROL.counter)["nextToDispatch"] == 1043
    rig.series.clock.advance(timedelta(seconds=1))


def _held(rig: SigningTestRig) -> str:
    following = rig.series.admit(1043)
    assert rig.series.start(following) == OutboxEffectOutcome.RETRY
    assert (
        rig.series.attributes(document_header_key(following))["fiscalStatus"]
        == FiscalStatus.ORDER_HOLD
    )
    assert rig.series.claims.read(SERIES.claim(1043)) is None
    assert rig.series.attributes(SERIES.counter)["inFlightSeq"] == 1042
    return following


def test_imported_slot_wait_preserves_order_and_control_capacity() -> None:
    rig, _, intent = _mixed(LAST)
    document = row_document_id(intent.message.resource_id, 2)
    receiver = reception_sequence(rig, faults=MemoryFaultInjector(frozenset({AFTER_WAITING_SLOT})))
    dispatch = _dispatch_key(rig, document)
    with pytest.raises(InjectedFault):
        rig.series.process(dispatch)
    attempt = StateKey(f"DOC#{document}", f"ATTEMPT#{attempt_id(rig, document)}")
    assert rig.series.attributes(attempt)["phase"] == AttemptPhase.WAITING_SLOT
    _held(rig)
    receiver.receive.assert_not_called()
    _control(rig, intent)
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1042
    resumed = reception_sequence(rig, RECEIVED)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    resumed.receive.assert_called_once()
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1043


def test_import_restart_cannot_release_uncertain_turn_before_query() -> None:
    rig, batch, intent = _mixed(LAST, interrupt=True)
    document = row_document_id(intent.message.resource_id, 2)
    timeout = SriReception(
        ReceptionStatus.UNCERTAIN, transport_failure=TransportFailure.READ_TIMEOUT
    )
    receiver = reception_sequence(rig, timeout)
    dispatch = _dispatch_key(rig, document)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    waiting = _held(rig)
    rig.series.clock.advance(timedelta(hours=2))
    importer = BatchImporter(
        BatchSource(batch.store, batch.objects),
        rig.series.outbox,
        rig.series.clock,
        MemoryFaultInjector(),
    )
    effects = BatchMaterializer(batch.service(), SCOPE).effects
    assert (
        importer.process(intent, SCOPE.target, lambda: 180_000, effects)
        == OutboxEffectOutcome.APPLIED
    )
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.RECONCILING
    )
    _control(rig, intent)
    (pending,) = rig.series.intents(waiting)
    assert rig.series.process(pending) == OutboxEffectOutcome.RETRY
    receiver.receive.assert_called_once()
    assert rig.series.attributes(SERIES.counter)["inFlightSeq"] == 1042
    assert rig.series.claims.read(SERIES.claim(1043)) is None
    _authorize_received(rig, document, 1)
    receiver.receive.assert_called_once()
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.AUTHORIZED
    )
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1043


def test_imported_r1_preserves_fiscal_identity_and_advances_once() -> None:
    rig, _, intent = _mixed(LAST)
    document = row_document_id(intent.message.resource_id, 2)
    failed = SriReception(
        ReceptionStatus.PRE_SEND_FAILURE, transport_failure=TransportFailure.CONNECT_ERROR
    )
    receiver = reception_sequence(rig, failed, RECEIVED)
    dispatch = _dispatch_key(rig, document)
    first = rig.series.attributes(SERIES.counter)["inFlightAttemptId"]
    assert isinstance(first, str)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    second = attempt_id(rig, document)
    assert second != first
    _held(rig)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    receiver.receive.assert_called_once()
    rig.series.clock.advance(R1_DELAY)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    assert rig.series.process(dispatch) == OutboxEffectOutcome.ALREADY_DONE
    assert receiver.receive.call_count == 2
    left = attempt_evidence(rig, document, first, "request")
    right = attempt_evidence(rig, document, second, "request")
    assert left["accessKey"] == right["accessKey"]
    assert left["signedSha256"] == right["signedSha256"]
    assert (
        attempt_evidence(rig, document, first, "result")["outcome"]
        == ReceptionStatus.PRE_SEND_FAILURE
    )
    assert attempt_evidence(rig, document, second, "result")["outcome"] == ReceptionStatus.RECEIVED
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1043


def _following() -> str:
    return json.dumps({**json.loads(LAST), "externalId": "next-row", "secuencial": "000001043"})


def test_imported_gap_requires_wait_or_a_void_before_dispatch() -> None:
    rig, _, intent = _mixed(_following())
    series = rig.series
    waiting = row_document_id(intent.message.resource_id, 2)
    (original,) = series.intents(waiting)
    assert series.start(waiting) == OutboxEffectOutcome.RETRY
    series.clock.advance(ORDER_HOLD_MAX)
    assert series.process(original) == OutboxEffectOutcome.RETRY
    header = document_header_key(waiting)
    assert series.attributes(header)["fiscalStatus"] == FiscalStatus.GAP_DECISION_REQUIRED
    assert series.resolve(GapResolution.TRANSMIT_OUT_OF_ORDER, "skip-invalid").status_code == 422
    assert series.resolve(GapResolution.WAIT, "hold-again").status_code == 202
    assert series.process(original) == OutboxEffectOutcome.RETRY
    assert series.attributes(header)["fiscalStatus"] == FiscalStatus.ORDER_HOLD
    _control(rig, intent)
    series.clock.advance(ORDER_HOLD_MAX)
    assert series.process(original) == OutboxEffectOutcome.RETRY
    assert series.attributes(header)["fiscalStatus"] == FiscalStatus.GAP_DECISION_REQUIRED
    assert series.resolve(GapResolution.SKIP_AND_CONTINUE, "void-gap").status_code == 202
    claim = series.claims.read(SERIES.claim(1042))
    assert claim and claim["outcome"] == "VOIDED"
    advance_bulk(rig, waiting)
    assert series.attributes(SERIES.counter)["inFlightSeq"] == 1043


@pytest.mark.parametrize("reverse", [True, False])
def test_imported_decreasing_dates_conflict_regardless_of_arrival(reverse: bool) -> None:
    later = json.dumps({**json.loads(LAST), "fechaEmision": "11/12/2026"})
    rows = (later, _following())
    rig, _, intent = _mixed(*(rows[::-1] if reverse else rows))
    first = row_document_id(intent.message.resource_id, 3 if reverse else 2)
    second = row_document_id(intent.message.resource_id, 2 if reverse else 3)
    (original,) = rig.series.intents(second)
    if reverse:
        assert rig.series.start(second) == OutboxEffectOutcome.RETRY
    reception_sequence(rig, RECEIVED)
    tuple(map(lambda stage: advance_bulk(rig, first), range(3)))
    if not reverse:
        assert rig.series.outbox.publish_pending(original, SCOPE.environment)
    assert rig.series.process(original) == OutboxEffectOutcome.APPLIED
    fields = rig.series.attributes(document_header_key(second))
    assert fields["fiscalStatus"] == FiscalStatus.CONFLICT
    assert fields["errorCode"] == SeriesErrorCode.DATE_ORDER_VIOLATION
    assert rig.series.claims.read(SERIES.claim(1043)) is None


def test_late_correction_excludes_next_batch_row_and_preserves_cursor() -> None:
    rig, _, intent = _mixed(LAST, _following())
    returned = row_document_id(intent.message.resource_id, 2)
    following = row_document_id(intent.message.resource_id, 3)
    reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, ("35",)))
    tuple(map(lambda stage: advance_bulk(rig, returned), range(3)))
    rig.patch_profile(StateChanges(assign={"correctionEnabled": True}))
    _control(rig, intent)
    assert _correct(rig, returned, "late-bulk", {"placa": "TST2026"}).status_code == 202
    before = rig.series.attributes(SERIES.counter)
    reception_sequence(rig, RECEIVED)

    def advance_revision() -> None:
        key = _revision_intent(rig, returned, INVOICE_OPERATION)
        assert rig.series.outbox.publish_pending(key, SCOPE.environment)
        assert rig.series.worker.process(key, SCOPE.environment, 2) == OutboxEffectOutcome.APPLIED

    advance_revision()
    ordinary = rig.series.intents(following)[0]
    assert rig.series.outbox.publish_pending(ordinary, SCOPE.environment)
    assert rig.series.process(ordinary) == OutboxEffectOutcome.RETRY
    assert rig.series.attributes(SERIES.counter)["inFlightSeq"] == 1042
    advance_revision()
    advance_revision()
    after = rig.series.attributes(SERIES.counter)
    assert before["nextToDispatch"] == after["nextToDispatch"] == 1043
    assert before["lastDispatchedDate"] == after["lastDispatchedDate"]
    assert rig.series.process(ordinary) == OutboxEffectOutcome.APPLIED
    assert rig.series.attributes(SERIES.counter)["inFlightSeq"] == 1043
