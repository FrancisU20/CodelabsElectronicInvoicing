import json
from dataclasses import replace
from datetime import timedelta
from gzip import compress
from hashlib import sha256
from unittest.mock import Mock

import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.dispatch.dispatch_invoice import AFTER_RECEIPT, AFTER_WAITING_SLOT
from invoicing.application.dispatch.dispatch_settings import R1_DELAY, SEND_LEASE
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.series.turn_receipt import TurnReceipt
from invoicing.application.signing.signing_error import SigningError
from invoicing.composition.intent_batch import consume
from invoicing.composition.runtime import Runtime
from invoicing.domain.dispatch.attempt_phase import AttemptPhase
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.dispatch.return_code import ReturnCode
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.messaging.intent_message import IntentMessage
from invoicing.ports.messaging.message_visibility import MessageVisibility
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.signing_request import SigningRequest
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.services.transport_failure import TransportFailure
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_value import StateValue
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import SERIES
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.signing_identity import generate_identity as _generate_identity
from tests.fakes.soap_receiver import attempt_evidence, attempt_id, reception_sequence


@pytest.fixture
def rig() -> SigningTestRig:
    return SigningTestRig(_generate_identity())


def _signed(rig: SigningTestRig) -> tuple[str, StateKey]:
    document, signing = rig.adjudicate()
    assert rig.series.outbox.publish_pending(signing, SCOPE.environment)
    assert rig.series.process(signing) == OutboxEffectOutcome.APPLIED
    (dispatch,) = tuple(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["state"] == IntentStatus.PENDING
        and rig.series.attributes(key)["operation"] == INVOICE_OPERATION
    )
    assert rig.series.outbox.publish_pending(dispatch, SCOPE.environment)
    return document, dispatch


@pytest.mark.arch("§1.1 P-06")
def test_certification_bulk_intent_stays_in_certification_after_promotion(
    rig: SigningTestRig,
) -> None:
    receiver = reception_sequence(
        rig,
        SriReception(ReceptionStatus.RECEIVED),
        faults=MemoryFaultInjector(frozenset({AFTER_WAITING_SLOT})),
    )
    production = FiscalEnvironment.PRODUCTION
    rig.patch_profile(StateChanges(assign={"activationGeneration": SCOPE.activation_generation}))
    document, dispatch = _signed(rig)
    original_request = rig.signer_spy.sign.call_args.args[0]
    with pytest.raises(InjectedFault):
        rig.series.worker.process(dispatch, SCOPE.environment, 1, lane=DispatchLane.BULK)
    receiver.receive.assert_not_called()

    promoted = SCOPE.activation_generation + 1
    rig.patch_profile(StateChanges(assign={"activationGeneration": promoted}))
    rig.series.state.transact(
        (
            StatePut(
                StateItem(
                    StateKey(f"ISSUER#{SCOPE.issuer_id}", f"PROFILE#{production}"),
                    {"activationGeneration": promoted},
                )
            ),
        )
    )

    with pytest.raises(SigningError):
        rig.signer.sign(replace(original_request, environment=production))
    assert (
        rig.series.worker.process(dispatch, production, 1, lane=DispatchLane.BULK)
        == OutboxEffectOutcome.IGNORED
    )
    receiver.receive.assert_not_called()
    assert (
        rig.series.worker.process(dispatch, SCOPE.environment, 1, lane=DispatchLane.BULK)
        == OutboxEffectOutcome.APPLIED
    )
    assert rig.series.attributes(document_header_key(document))["activationGeneration"] == (
        SCOPE.activation_generation
    )
    assert receiver.receive.call_args.args[0] == SCOPE.environment
    assert receiver.receive.call_count == 1


@pytest.mark.arch("§4")
def test_signed_document_enqueues_dispatch_in_the_signing_transaction(rig: SigningTestRig) -> None:
    document, signing = rig.adjudicate()
    assert rig.series.outbox.publish_pending(signing, SCOPE.environment)
    before = rig.series.intents(document)

    def sign_and_conflict(request: SigningRequest) -> bytes:
        signed = rig.signer.sign(request)
        rig.series.arm_write_conflicts(1)
        return signed

    rig.signer_spy.sign.side_effect = sign_and_conflict
    assert rig.series.process(signing) == OutboxEffectOutcome.RETRY
    assert rig.series.intents(document) == before
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.NUMBER_CLAIMED
    )

    assert rig.series.process(signing) == OutboxEffectOutcome.APPLIED
    new = {
        rig.series.attributes(key)["operation"]: key
        for key in rig.series.intents(document)
        if key not in before
    }
    assert new.keys() == {INVOICE_OPERATION, DeliveryOperation.INITIAL}
    dispatch = new[INVOICE_OPERATION]
    assert rig.series.attributes(dispatch)["state"] == IntentStatus.PENDING
    assert rig.series.attributes(signing)["state"] == IntentStatus.DONE
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"] == FiscalStatus.SIGNED
    )


@pytest.mark.arch("§7.3 §8")
def test_signed_document_is_sent_in_the_same_pass_that_registers_the_attempt(
    rig: SigningTestRig, caplog: pytest.LogCaptureFixture
) -> None:
    receiver = reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    document, dispatch = _signed(rig)
    rig.series.clock.advance_on_read = timedelta(milliseconds=1)
    caplog.clear()

    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED

    receiver.receive.assert_called_once()
    assert rig.series.attributes(dispatch)["publishCount"] == 1
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.SRI_RECEIVED
    )
    assert all("dispatch_deferred" not in record.getMessage() for record in caplog.records)


@pytest.mark.arch("§7.2")
def test_received_result_releases_the_turn_and_wakes_the_next_number_atomically(
    rig: SigningTestRig,
) -> None:
    receiver = reception_sequence(rig)
    document, dispatch = _signed(rig)
    following = rig.series.admit(1043)
    original_intents = rig.series.intents(following)
    counter = rig.series.attributes(SERIES.counter)

    def receive_and_conflict(environment: FiscalEnvironment, content: bytes) -> SriReception:
        assert environment == SCOPE.environment and content
        rig.series.arm_write_conflicts(1)
        return SriReception(ReceptionStatus.RECEIVED, response=b"fixture-ack")

    receiver.receive.side_effect = receive_and_conflict
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    assert (
        attempt_evidence(rig, document, attempt_id(rig, document), "result")["outcome"]
        == ReceptionStatus.RECEIVED
    )
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.SUBMITTING
    )
    assert rig.series.attributes(SERIES.counter) == counter
    assert rig.series.intents(following) == original_intents

    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.SRI_RECEIVED
    )
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1043
    assert len(rig.series.intents(following)) == 2
    assert rig.series.attributes(dispatch)["state"] == IntentStatus.DONE
    assert receiver.receive.call_count == 1


@pytest.mark.arch("§7.2")
@pytest.mark.parametrize(
    "code", [ReturnCode.INVALID_DOCUMENT, ReturnCode.INVALID_DATE, ReturnCode.LATE_ISSUE_DATE]
)
def test_classified_return_advances_the_series_once(rig: SigningTestRig, code: ReturnCode) -> None:
    receiver = reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, (code,)))
    document, dispatch = _signed(rig)

    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    assert rig.series.process(dispatch) == OutboxEffectOutcome.ALREADY_DONE

    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.RETURNED
    )
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1043
    assert receiver.receive.call_count == 1


@pytest.mark.arch("§7.2")
@pytest.mark.parametrize("code", ["999", ReturnCode.ACCESS_KEY_REGISTERED])
def test_return_with_an_unknown_or_registered_key_code_keeps_the_turn_in_reconciling(
    rig: SigningTestRig, code: str
) -> None:
    reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, (code,)))
    document, dispatch = _signed(rig)

    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED

    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.RECONCILING
    )
    assert rig.series.attributes(SERIES.counter)["inFlightSeq"] == 1042
    assert ("UnclassifiedReturn" in rig.series.observer.metrics) == (code == "999")


@pytest.mark.arch("§7.3")
def test_crash_while_waiting_for_a_slot_resumes_the_same_attempt(rig: SigningTestRig) -> None:
    receiver = reception_sequence(
        rig,
        SriReception(ReceptionStatus.RECEIVED),
        faults=MemoryFaultInjector(frozenset({AFTER_WAITING_SLOT})),
    )
    document, dispatch = _signed(rig)

    with pytest.raises(InjectedFault):
        rig.series.process(dispatch)
    first = attempt_id(rig, document)
    request = attempt_evidence(rig, document, first, "request")
    receiver.receive.assert_not_called()
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED

    assert attempt_id(rig, document) == first
    assert attempt_evidence(rig, document, first, "request") == request
    assert attempt_evidence(rig, document, first, "result")["outcome"] == ReceptionStatus.RECEIVED
    receiver.receive.assert_called_once()


@pytest.mark.arch("P-04")
def test_crash_after_sending_records_uncertain_and_never_resends(rig: SigningTestRig) -> None:
    receiver = reception_sequence(
        rig,
        SriReception(ReceptionStatus.RECEIVED),
        faults=MemoryFaultInjector(frozenset({AFTER_RECEIPT})),
    )
    document, dispatch = _signed(rig)

    with pytest.raises(InjectedFault):
        rig.series.process(dispatch)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    rig.series.clock.advance(SEND_LEASE)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    rig.series.clock.advance(timedelta(hours=2))
    assert rig.series.process(dispatch) == OutboxEffectOutcome.ALREADY_DONE

    header = rig.series.attributes(document_header_key(document))
    assert header["fiscalStatus"] == FiscalStatus.RECONCILING
    assert header["reconcileAlertAt"] == epoch_ms(
        rig.series.clock.now() - SEND_LEASE - timedelta(hours=1)
    )
    assert rig.series.attributes(SERIES.counter)["inFlightSeq"] == 1042
    assert (
        attempt_evidence(rig, document, attempt_id(rig, document), "result")["outcome"]
        == ReceptionStatus.UNCERTAIN
    )
    receiver.receive.assert_called_once()


@pytest.mark.arch("P-14")
def test_p14_waiting_for_a_slot_keeps_the_following_number_out(
    rig: SigningTestRig, caplog: pytest.LogCaptureFixture
) -> None:
    receiver = reception_sequence(rig, faults=MemoryFaultInjector(frozenset({AFTER_WAITING_SLOT})))
    document, dispatch = _signed(rig)
    following = rig.series.admit(1043)

    with pytest.raises(InjectedFault):
        rig.series.process(dispatch)
    attempt = StateKey(f"DOC#{document}", f"ATTEMPT#{attempt_id(rig, document)}")
    assert rig.series.attributes(attempt)["phase"] == AttemptPhase.WAITING_SLOT
    assert rig.series.start(following) == OutboxEffectOutcome.RETRY

    assert (
        rig.series.attributes(document_header_key(following))["fiscalStatus"]
        == FiscalStatus.ORDER_HOLD
    )
    receiver.receive.assert_not_called()

    _deny_reception_slot_briefly(rig)
    caplog.clear()
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    log = [
        record.getMessage()
        for record in caplog.records
        if record.name.endswith(".dispatch_invoice")
    ]
    (message,) = log
    details = json.loads(message)
    assert set(details) == {"event", "reason", "delayMs"}
    assert details["event"] == "dispatch_deferred" and details["reason"] == "slot"
    assert 1_000 <= details["delayMs"] < 2_000
    assert SCOPE.issuer_id not in message and rig.access_key(document) not in message
    assert document not in message and SCOPE.issuer_ruc not in message


@pytest.mark.arch("§7.3 §8")
def test_slot_deferral_is_redriven_after_its_retry_delay_without_the_reconciler(
    rig: SigningTestRig,
) -> None:
    receiver = reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    document, dispatch = _signed(rig)
    _deny_reception_slot_briefly(rig)
    queue = rig.series.queue
    original = queue.messages()[-1]
    count = len(queue.messages())

    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    (scheduled,) = queue.messages()[count:]
    (delay,) = queue.delays()[count:]
    assert scheduled == original
    assert delay in {1, 2}
    assert rig.series.attributes(dispatch)["publishCount"] == 2
    receiver.receive.assert_not_called()

    rig.series.clock.advance(timedelta(seconds=delay))
    message_key = StateKey(f"DOC#{scheduled.resource_id}", f"INTENT#{scheduled.intent_id}")
    assert message_key == dispatch
    assert rig.series.process(message_key) == OutboxEffectOutcome.APPLIED
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.SRI_RECEIVED
    )
    receiver.receive.assert_called_once()


def _deny_reception_slot_briefly(rig: SigningTestRig) -> None:
    breaker = StateKey(LIMIT_PARTITION, "BREAKER")
    state = StateItem(breaker, {"openUntil": epoch_ms(rig.series.clock.now()) + 500})
    rig.series.state.transact((StatePut(state),))


@pytest.mark.arch("P-14")
def test_p14_uncertain_reception_keeps_turn_and_blocks_following_number(
    rig: SigningTestRig,
) -> None:
    receiver = reception_sequence(
        rig,
        SriReception(
            ReceptionStatus.UNCERTAIN,
            transport_failure=TransportFailure.READ_TIMEOUT,
        ),
    )
    document, dispatch = _signed(rig)
    following = rig.series.admit(1043)

    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    assert rig.series.start(following) == OutboxEffectOutcome.RETRY
    rig.series.clock.advance(timedelta(hours=2))

    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.RECONCILING
    )
    assert rig.series.attributes(SERIES.counter)["inFlightSeq"] == 1042
    receiver.receive.assert_called_once()


@pytest.mark.arch("P-14")
def test_p14_pre_send_failure_then_received_advances_the_series_once(rig: SigningTestRig) -> None:
    receiver = reception_sequence(
        rig,
        SriReception(
            ReceptionStatus.PRE_SEND_FAILURE,
            transport_failure=TransportFailure.CONNECT_ERROR,
        ),
        SriReception(ReceptionStatus.RECEIVED),
    )
    document, dispatch = _signed(rig)
    original = rig.series.attributes(SERIES.counter)
    first = original["inFlightAttemptId"]
    assert isinstance(first, str)
    following = rig.series.admit(1043)

    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    second = attempt_id(rig, document)
    assert second != first
    assert rig.series.start(following) == OutboxEffectOutcome.RETRY
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    assert receiver.receive.call_count == 1
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1042
    rig.series.clock.advance(R1_DELAY)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED

    left = attempt_evidence(rig, document, first, "request")
    right = attempt_evidence(rig, document, second, "request")
    assert left["signedSha256"] == right["signedSha256"]
    assert left["accessKey"] == right["accessKey"]
    assert (
        attempt_evidence(rig, document, first, "result")["outcome"]
        == ReceptionStatus.PRE_SEND_FAILURE
    )
    assert attempt_evidence(rig, document, second, "result")["outcome"] == ReceptionStatus.RECEIVED
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1043
    assert receiver.receive.call_count == 2
    assert receiver.receive.call_args_list[0] == receiver.receive.call_args_list[1]


@pytest.mark.arch("§7.2")
def test_closed_attempt_result_cannot_move_the_series(rig: SigningTestRig) -> None:
    reception_sequence(rig, SriReception(ReceptionStatus.PRE_SEND_FAILURE))
    _document, dispatch = _signed(rig)
    counter = rig.series.attributes(SERIES.counter)
    attempt, version = counter["inFlightAttemptId"], counter["turnVersion"]
    assert isinstance(attempt, str) and type(version) is int
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    current = rig.series.attributes(SERIES.counter)

    assert not rig.series.release.execute(
        TurnReceipt(SERIES, attempt, version, ReceptionStatus.RECEIVED)
    )
    assert rig.series.attributes(SERIES.counter) == current


@pytest.mark.arch("§8")
def test_replaying_a_pre_send_failure_opens_the_circuit_without_sending_again(
    rig: SigningTestRig,
) -> None:
    receiver = reception_sequence(rig)
    document, dispatch = _signed(rig)
    breaker = StateKey(f"SOAP_LIMIT#{SCOPE.environment}#validarComprobante", "BREAKER")

    def fail_and_conflict(_environment: FiscalEnvironment, _content: bytes) -> SriReception:
        rig.series.arm_write_conflicts(1)
        return SriReception(
            ReceptionStatus.PRE_SEND_FAILURE,
            transport_failure=TransportFailure.CONNECT_ERROR,
        )

    receiver.receive.side_effect = fail_and_conflict
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    first = attempt_id(rig, document)
    assert rig.series.state.get_strong(breaker) is None

    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY

    assert attempt_id(rig, document) != first
    assert rig.series.attributes(breaker)["openUntil"] == int(
        (rig.series.clock.now() + R1_DELAY).timestamp() * 1000
    )
    receiver.receive.assert_called_once()


LIMIT_PARTITION = f"SOAP_LIMIT#{SCOPE.environment}#validarComprobante"


@pytest.mark.arch("§8")
@pytest.mark.parametrize("outcome", [ReceptionStatus.RECEIVED, ReceptionStatus.PRE_SEND_FAILURE])
def test_completed_attempt_returns_its_slots(rig: SigningTestRig, outcome: ReceptionStatus) -> None:
    reception_sequence(rig, SriReception(outcome, transport_failure=TransportFailure.CONNECT_ERROR))
    _document, dispatch = _signed(rig)

    rig.series.process(dispatch)

    slots = (
        StateKey(LIMIT_PARTITION, "SLOT#0"),
        StateKey(f"{LIMIT_PARTITION}#ISSUER#{SCOPE.issuer_id}", "SLOT#0"),
    )
    assert all("holder" not in rig.series.attributes(key) for key in slots)


@pytest.mark.arch("§7.2")
@pytest.mark.parametrize(
    "codes",
    [
        (ReturnCode.SEQUENTIAL_REGISTERED,),
        (ReturnCode.ACCESS_KEY_PROCESSING,),
        (ReturnCode.ACCESS_KEY_PROCESSING, ReturnCode.INTERNAL_ERROR),
        (ReturnCode.INTERNAL_ERROR,),
        (ReturnCode.INVALID_DOCUMENT, ReturnCode.ACCESS_KEY_REGISTERED),
    ],
)
def test_reconcile_codes_keep_the_turn_even_with_other_returned_codes(
    rig: SigningTestRig, codes: tuple[str, ...]
) -> None:
    reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, codes, b"fixture-legacy"))
    document, dispatch = _signed(rig)

    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED

    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.RECONCILING
    )
    assert rig.series.attributes(SERIES.counter)["inFlightSeq"] == 1042


@pytest.mark.arch("§7.3")
def test_uninterpretable_receipt_emits_unclassified_return(rig: SigningTestRig) -> None:
    reception_sequence(
        rig,
        SriReception(
            ReceptionStatus.UNCERTAIN,
            response=b"fixture-invalid-soap",
            transport_failure=TransportFailure.INVALID_SOAP,
        ),
    )
    _document, dispatch = _signed(rig)

    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED

    assert "UnclassifiedReturn" in rig.series.observer.metrics


@pytest.mark.arch("P-14")
@pytest.mark.parametrize("outcome", [ReceptionStatus.PRE_SEND_FAILURE, ReceptionStatus.RECEIVED])
def test_result_does_not_move_a_turn_frozen_during_the_call(
    rig: SigningTestRig, outcome: ReceptionStatus
) -> None:
    receiver = reception_sequence(rig)
    document, dispatch = _signed(rig)
    first = rig.series.attributes(SERIES.counter)["inFlightAttemptId"]

    def freeze_and_answer(_environment: FiscalEnvironment, _content: bytes) -> SriReception:
        rig.series.state.transact(
            (StatePatch(SERIES.counter, StateChanges(assign={"frozen": True}), ()),)
        )
        return SriReception(outcome, transport_failure=TransportFailure.CONNECT_ERROR)

    receiver.receive.side_effect = freeze_and_answer

    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY

    frozen_counter = rig.series.attributes(SERIES.counter)
    assert frozen_counter["inFlightAttemptId"] == first
    assert frozen_counter["nextToDispatch"] == 1042
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.SUBMITTING
    )


def _repoint_revision(rig: SigningTestRig, document: str, changes: dict[str, StateValue]) -> None:
    revision = StateKey(f"DOC#{document}", "REV#1")
    rig.series.state.transact((StatePatch(revision, StateChanges(assign=changes), ()),))


@pytest.mark.arch("§7.3")
def test_dispatch_does_not_send_bytes_whose_digest_differs_from_the_revision(
    rig: SigningTestRig,
) -> None:
    receiver = reception_sequence(rig, SriReception(ReceptionStatus.RECEIVED))
    document, dispatch = _signed(rig)
    _repoint_revision(rig, document, {"signedSha256": sha256(b"fixture-wrong").hexdigest()})

    with pytest.raises(ValueError, match="digest"):
        rig.series.process(dispatch)

    receiver.receive.assert_not_called()


@pytest.mark.arch("§7.3")
def test_dispatch_does_not_send_a_revision_repointed_after_its_request(
    rig: SigningTestRig,
) -> None:
    receiver = reception_sequence(
        rig,
        SriReception(ReceptionStatus.RECEIVED),
        faults=MemoryFaultInjector(frozenset({AFTER_WAITING_SLOT})),
    )
    document, dispatch = _signed(rig)
    with pytest.raises(InjectedFault):
        rig.series.process(dispatch)
    other = b"<factura>fixture-other</factura>"
    stored = rig.series.objects.put_if_absent("signed/fixture-other.xml.gz", compress(other))
    _repoint_revision(
        rig,
        document,
        {
            "signedKey": stored.key,
            "signedVersionId": stored.version_id,
            "signedSha256": sha256(other).hexdigest(),
        },
    )

    with pytest.raises(ValueError, match="immutable request"):
        rig.series.process(dispatch)

    receiver.receive.assert_not_called()


def _dispatch_event(message: IntentMessage, count: int) -> JsonValue:
    body = json.dumps(
        {
            "issuerId": message.issuer_id,
            "resourceId": message.resource_id,
            "intentId": message.intent_id,
        }
    )
    return {
        "Records": [
            {
                "messageId": "dispatch",
                "body": body,
                "attributes": {"ApproximateReceiveCount": str(count)},
                "eventSourceARN": "fixture",
                "receiptHandle": f"receipt-{count}",
            }
        ]
    }


def _deliver_bulk(
    rig: SigningTestRig, visibility: MessageVisibility, count: int
) -> dict[str, JsonValue]:
    series = rig.series
    message = series.queue.messages()[-1]
    runtime = Mock(
        spec=Runtime, store=series.state, environment=SCOPE.environment, observer=series.observer
    )
    return consume(
        runtime,
        _dispatch_event(message, count),
        lambda intent: series.worker.process(
            intent.key, SCOPE.environment, intent.revision, lane=DispatchLane.BULK
        ),
        visibility=visibility,
    )


def _assert_archived_conflict(
    rig: SigningTestRig, document: str, dispatch: StateKey, slots: tuple[StateKey, StateKey]
) -> None:
    series = rig.series
    attempt = attempt_id(rig, document)
    assert (
        series.attributes(document_header_key(document))["fiscalStatus"] == FiscalStatus.SUBMITTING
    )
    assert (
        series.attributes(StateKey(dispatch.partition_key, f"ATTEMPT#{attempt}"))["phase"]
        == AttemptPhase.SENDING
    )
    assert attempt_evidence(rig, document, attempt, "result")["outcome"] == ReceptionStatus.RECEIVED
    assert all(series.attributes(slot)["holder"] == attempt for slot in slots)


@pytest.mark.arch("§7.3 §8")
def test_feed_conflict_after_reception_resumes_without_resending(rig: SigningTestRig) -> None:
    receiver = reception_sequence(rig)
    document, dispatch = _signed(rig)
    series = rig.series
    visibility = Mock(spec=MessageVisibility)
    slots = (
        StateKey(LIMIT_PARTITION, "SLOT#0"),
        StateKey(f"{LIMIT_PARTITION}#ISSUER#{SCOPE.issuer_id}", "SLOT#0"),
    )

    def receive(environment: FiscalEnvironment, content: bytes) -> SriReception:
        assert environment == SCOPE.environment and content
        series.arm_write_conflicts(1)
        return SriReception(ReceptionStatus.RECEIVED, response=b"fixture-ack")

    receiver.receive.side_effect = receive
    assert _deliver_bulk(rig, visibility, 1) == {
        "batchItemFailures": [{"itemIdentifier": "dispatch"}]
    }
    _assert_archived_conflict(rig, document, dispatch, slots)
    visibility.postpone.assert_called_once()
    assert visibility.postpone.call_args.args[-1] in (1, 2)

    series.clock.advance(timedelta(seconds=2))
    assert _deliver_bulk(rig, visibility, 2) == {"batchItemFailures": []}
    assert (
        series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.SRI_RECEIVED
    )
    assert series.attributes(dispatch)["state"] == IntentStatus.DONE
    receiver.receive.assert_called_once()
    assert all("holder" not in series.attributes(slot) for slot in slots)


def _deliver_before_publication(
    rig: SigningTestRig, dispatch: StateKey, visibility: Mock, receiver: Mock
) -> None:
    series = rig.series
    series.state.transact(
        (StatePatch(dispatch, StateChanges(assign={"state": IntentStatus.CLAIMED})),)
    )
    assert _deliver_bulk(rig, visibility, 1) == {
        "batchItemFailures": [{"itemIdentifier": "dispatch"}]
    }
    visibility.postpone.assert_called_once()
    assert visibility.postpone.call_args.args[-1] in (1, 2)
    receiver.receive.assert_not_called()
    assert "IntentPublicationPending" in series.observer.metrics

    series.state.transact(
        (StatePatch(dispatch, StateChanges(assign={"state": IntentStatus.PUBLISHED})),)
    )
    series.clock.advance(timedelta(seconds=2))


@pytest.mark.arch("§7.3 §8")
def test_feed_conflict_after_pending_publication_resumes_without_resending(
    rig: SigningTestRig,
) -> None:
    receiver = reception_sequence(rig)
    document, dispatch = _signed(rig)
    series = rig.series
    visibility = Mock(spec=MessageVisibility)
    slots = (
        StateKey(LIMIT_PARTITION, "SLOT#0"),
        StateKey(f"{LIMIT_PARTITION}#ISSUER#{SCOPE.issuer_id}", "SLOT#0"),
    )
    unacknowledged = {"batchItemFailures": [{"itemIdentifier": "dispatch"}]}

    def receive(environment: FiscalEnvironment, content: bytes) -> SriReception:
        assert environment == SCOPE.environment and content
        series.arm_write_conflicts(1)
        return SriReception(ReceptionStatus.RECEIVED, response=b"fixture-ack")

    _deliver_before_publication(rig, dispatch, visibility, receiver)
    receiver.receive.side_effect = receive
    assert _deliver_bulk(rig, visibility, 2) == unacknowledged
    _assert_archived_conflict(rig, document, dispatch, slots)
    assert visibility.postpone.call_count == 2
    assert visibility.postpone.call_args.args[-1] in (1, 2)

    series.clock.advance(timedelta(seconds=2))
    assert _deliver_bulk(rig, visibility, 3) == {"batchItemFailures": []}
    assert (
        series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.SRI_RECEIVED
    )
    assert series.attributes(dispatch)["state"] == IntentStatus.DONE
    receiver.receive.assert_called_once()
    assert all("holder" not in series.attributes(slot) for slot in slots)


@pytest.mark.arch("§8")
def test_open_circuit_schedules_reception_after_cooldown(rig: SigningTestRig) -> None:
    receiver = reception_sequence(rig)
    document, dispatch = _signed(rig)
    breaker = StateKey(LIMIT_PARTITION, "BREAKER")
    until = epoch_ms(rig.series.clock.now() + timedelta(minutes=4))
    rig.series.state.transact((StatePut(StateItem(breaker, {"openUntil": until})),))

    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY

    assert 240 <= rig.series.queue.delays()[-1] <= 245
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.SUBMITTING
    )
    receiver.receive.assert_not_called()


@pytest.mark.arch("§8")
@pytest.mark.parametrize(
    "receipt",
    [
        SriReception(
            ReceptionStatus.PRE_SEND_FAILURE, transport_failure=TransportFailure.POOL_TIMEOUT
        ),
        SriReception(
            ReceptionStatus.UNCERTAIN,
            transport_failure=TransportFailure.HTTP_STATUS,
            client_error=True,
        ),
    ],
)
def test_local_failure_does_not_suspend_other_issuers(
    rig: SigningTestRig, receipt: SriReception
) -> None:
    reception_sequence(rig, receipt)
    _document, dispatch = _signed(rig)

    rig.series.process(dispatch)

    assert rig.series.state.get_strong(StateKey(LIMIT_PARTITION, "BREAKER")) is None


@pytest.mark.arch("§7.3 §8")
def test_conflicting_failure_replay_keeps_exactly_one_successor_request(
    rig: SigningTestRig,
) -> None:
    receiver = reception_sequence(rig)
    document, dispatch = _signed(rig)

    def fail_once(_environment: FiscalEnvironment, _content: bytes) -> SriReception:
        if receiver.receive.call_count == 1:
            rig.series.arm_write_conflicts(1)
            return SriReception(
                ReceptionStatus.PRE_SEND_FAILURE, transport_failure=TransportFailure.CONNECT_ERROR
            )
        return SriReception(ReceptionStatus.RECEIVED)

    receiver.receive.side_effect = fail_once
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    first = attempt_id(rig, document)
    rig.series.clock.advance(timedelta(seconds=1))
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    second = attempt_id(rig, document)
    rig.series.clock.advance(R1_DELAY)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED

    prefix = f"attempts/{SCOPE.environment}/{SCOPE.issuer_id}/{rig.access_key(document)}/"
    evidence = rig.series.objects.list_prefix(prefix, limit=10)
    assert {entry.key for entry in evidence.objects} == {
        f"{prefix}{attempt}.{kind}.json"
        for attempt in (first, second)
        for kind in ("request", "result")
    }
    assert receiver.receive.call_count == 2
