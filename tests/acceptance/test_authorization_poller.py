from datetime import timedelta
from gzip import compress, decompress
from hashlib import sha256
from unittest.mock import Mock

import pytest
from lxml import etree

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.authorization.authorization_poller import AuthorizationPoller
from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.dispatch_settings import CERTIFICATION_LIMITS
from invoicing.application.dispatch.soap_fairness import SECOND_MS
from invoicing.application.dispatch.soap_limiter import SoapLimiter
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import epoch_ms
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.dispatch.return_code import ReturnCode
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.services.transport_failure import TransportFailure
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation
from invoicing.ports.state.state_value import StateScalar
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import FEED_EVENTS, SERIES
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.acceptance.test_soap_dispatch import _signed
from tests.acceptance.test_soap_dispatch import rig as rig
from tests.fakes.authorized_document import authorize_received
from tests.fakes.authorized_document import authorizer as _authorizer
from tests.fakes.authorized_document import entry as _entry
from tests.fakes.authorized_document import poller as _poller
from tests.fakes.authorized_document import ready as _ready
from tests.fakes.authorized_document import signed_xml as _signed_xml
from tests.fakes.authorized_document import soap as _soap
from tests.fakes.memory_queue import MemoryQueue
from tests.fakes.signing_identity import generate_identity as _generate_identity
from tests.fakes.soap_receiver import reception_sequence
from tests.integration.acceptance_stores import AcceptanceStores


def _start(rig: SigningTestRig, *, received: bool = False) -> tuple[str, StateKey, Mock]:
    reception = (
        SriReception(ReceptionStatus.RECEIVED)
        if received
        else SriReception(
            ReceptionStatus.UNCERTAIN, transport_failure=TransportFailure.READ_TIMEOUT
        )
    )
    _authorize_queue(rig)
    receiver = reception_sequence(rig, reception)
    document, dispatch = _signed(rig)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    (intent,) = tuple(
        key
        for key in rig.series.intents(document)
        if rig.series.attributes(key)["operation"] == "AUTHORIZATION"
    )
    return document, intent, receiver


def _authorize_queue(rig: SigningTestRig) -> MemoryQueue:
    series = rig.series
    authorization_queue = MemoryQueue()
    series.outbox = OutboxPublisher(
        series.state,
        series.queue,
        series.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=series.observer,
        authorization_queue=authorization_queue,
    )
    return authorization_queue


def _authorized_key(rig: SigningTestRig, document: str) -> str:
    return (
        f"authorized/{SCOPE.environment}/{SCOPE.issuer_id}/{rig.access_key(document)}/rev-1.xml.gz"
    )


@pytest.mark.arch("§4")
@pytest.mark.parametrize("received", [True, False])
def test_reception_result_enqueues_authorization_in_the_completion_transaction(
    rig: SigningTestRig, received: bool
) -> None:
    receiver = reception_sequence(rig)
    document, dispatch = _signed(rig)
    original = rig.series.intents(document)

    def conflict(*arguments: object) -> SriReception:
        rig.series.arm_write_conflicts(1)
        return SriReception(ReceptionStatus.RECEIVED if received else ReceptionStatus.UNCERTAIN)

    receiver.receive.side_effect = conflict
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    assert rig.series.intents(document) == original
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    (intent,) = tuple(key for key in rig.series.intents(document) if key not in original)
    row = rig.series.attributes(intent)
    assert row["operation"] == "AUTHORIZATION"
    assert row["dueAt"] == epoch_ms(rig.series.clock.now() + timedelta(seconds=5))
    assert receiver.receive.call_count == 1


@pytest.mark.arch("§4")
def test_classified_return_does_not_enqueue_authorization(rig: SigningTestRig) -> None:
    reception_sequence(rig, SriReception(ReceptionStatus.RETURNED, (ReturnCode.INVALID_DOCUMENT,)))
    document, dispatch = _signed(rig)
    original = rig.series.intents(document)
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    assert rig.series.intents(document) == original


@pytest.mark.arch("§5.1")
@pytest.mark.arch("P-04")
def test_two_hours_without_match_alerts_once_and_never_resends(
    acceptance_stores: AcceptanceStores,
) -> None:
    rig = SigningTestRig(_generate_identity(), acceptance_stores)
    document, intent, receiver = _start(rig)
    original = rig.series.attributes(document_header_key(document))
    original_intents = rig.series.intents(document)
    authorizer = Mock()
    authorizer.authorize.return_value = _soap(rig.access_key(document))
    poller = _poller(rig, authorizer)
    _ready(rig, intent)
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY

    base = rig.series.attributes(document_header_key(document))["authorizationBaseAt"]
    assert type(base) is int
    _poll_two_hours_with_one_alert(rig, poller, intent, base)
    assert rig.series.intents(document) == original_intents
    header = rig.series.attributes(document_header_key(document))
    assert header["fiscalStatus"] == FiscalStatus.RECONCILING
    assert header["accessKey"] == original["accessKey"]
    assert header["currentAttemptId"] == original["currentAttemptId"]
    assert header["sequential"] == 1042
    assert rig.series.observer.metrics.count("ReconcileOverdue") == 1
    assert rig.series.attributes(SERIES.counter)["inFlightSeq"] == 1042
    assert rig.series.objects.get(_authorized_key(rig, document)) is None
    assert authorizer.authorize.call_count == 9
    receiver.receive.assert_called_once()


def _poll_two_hours_with_one_alert(
    rig: SigningTestRig, poller: AuthorizationPoller, intent: StateKey, base: int
) -> None:
    def tick(interval: int) -> None:
        _advance_to(rig, base + interval * (ONE_HOUR_MS // 4))
        assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
        assert rig.series.observer.metrics.count("ReconcileOverdue") == int(interval >= 4)

    tuple(map(tick, range(1, 9)))
    header = StateKey(intent.partition_key, "HEADER")
    recorded = rig.series.attributes(header)
    assert recorded["reconcileAlertAt"] == recorded["reconcileAlertedAt"] == base + ONE_HOUR_MS


@pytest.mark.arch("§5.1")
def test_escalation_keeps_polling_hourly_and_retains_the_turn(rig: SigningTestRig) -> None:
    document, intent, receiver = _start(rig)
    authorizer = Mock()
    authorizer.authorize.return_value = _soap(rig.access_key(document))
    poller = _poller(rig, authorizer)
    _ready(rig, intent)
    rig.series.clock.advance(timedelta(hours=24))
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    marked = rig.series.attributes(document_header_key(document))["reconcileEscalatedAt"]
    assert rig.series.attributes(intent)["dueAt"] == epoch_ms(
        rig.series.clock.now() + timedelta(hours=1)
    )
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    assert authorizer.authorize.call_count == 1
    rig.series.clock.advance(timedelta(hours=1))
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    assert rig.series.attributes(document_header_key(document))["reconcileEscalatedAt"] == marked
    assert rig.series.observer.metrics.count("ReconcileEscalated") == 1
    assert rig.series.attributes(SERIES.counter)["inFlightSeq"] == 1042
    assert authorizer.authorize.call_count == 2
    receiver.receive.assert_called_once()


@pytest.mark.arch("§7.2")
@pytest.mark.arch("§7.3")
@pytest.mark.parametrize("received", [True, False])
def test_persisted_authorization_is_replayed_and_turn_only_advances_if_held(
    rig: SigningTestRig, received: bool
) -> None:
    document, intent, receiver = _start(rig, received=received)
    following = rig.series.admit(1043)
    before = rig.series.intents(following)
    signed = _signed_xml(rig, document)
    answer = _soap(rig.access_key(document), _entry(signed))
    authorizer = Mock()

    def conflict(*arguments: object) -> bytes:
        rig.series.arm_write_conflicts(1)
        return answer

    authorizer.authorize.side_effect = conflict
    poller = _poller(rig, authorizer)
    _ready(rig, intent)
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    stored = rig.series.objects.get(_authorized_key(rig, document))
    assert stored is not None
    assert etree.fromstring(decompress(stored.content)).tag == "autorizacion"
    assert rig.series.intents(following) == before
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.APPLIED
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.ALREADY_DONE
    header = rig.series.attributes(document_header_key(document))
    assert header["fiscalStatus"] == FiscalStatus.AUTHORIZED
    assert header["authorizedVersionId"] == stored.reference.version_id
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1043
    assert len(rig.series.intents(following)) == len(before) + (not received)
    terminal_events = tuple(
        item
        for item in rig.series.state.query_strong(FEED_EVENTS, limit=100).items
        if item.attributes["documentId"] == document
        and item.attributes["fiscalStatus"] == FiscalStatus.AUTHORIZED
    )
    assert len(terminal_events) == 1
    authorizer.authorize.assert_called_once()
    receiver.receive.assert_called_once()


@pytest.mark.arch("§7.2")
def test_turn_frozen_during_authorization_blocks_the_result(rig: SigningTestRig) -> None:
    document, intent, _ = _start(rig)
    answer = _soap(rig.access_key(document), _entry(_signed_xml(rig, document)))
    authorizer = Mock()

    def freeze(*arguments: object) -> bytes:
        rig.series.state.transact(
            (StatePatch(SERIES.counter, StateChanges(assign={"frozen": True})),)
        )
        return answer

    authorizer.authorize.side_effect = freeze
    _ready(rig, intent)
    assert (
        _poller(rig, authorizer).process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    )
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1042
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.RECONCILING
    )
    assert rig.series.attributes(intent)["state"] == IntentStatus.PUBLISHED


@pytest.mark.arch("§7.2")
@pytest.mark.parametrize(
    ("target", "field", "changed"),
    [
        ("header", "fiscalStatus", FiscalStatus.RETURNED),
        ("header", "revision", 2),
        ("header", "accessKey", "different-key"),
        ("header", "currentAttemptId", "new-attempt"),
        ("counter", "turnVersion", 99),
        ("counter", "inFlightSeq", 1043),
        ("counter", "frozen", True),
        ("counter", "inFlightAttemptId", "new-attempt"),
        ("intent", "version", 99),
    ],
)
def test_result_checks_snapshot_inside_transaction(
    rig: SigningTestRig,
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    field: str,
    changed: StateScalar,
) -> None:
    document, intent, _ = _start(rig)
    header = document_header_key(document)
    changed_key = {"header": header, "counter": SERIES.counter, "intent": intent}[target]
    authorizer = Mock()
    authorizer.authorize.return_value = _soap(
        rig.access_key(document), _entry(_signed_xml(rig, document))
    )
    _ready(rig, intent)
    original = rig.series.state.transact

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        if any(operation.key == intent for operation in operations):
            original((StatePatch(changed_key, StateChanges(assign={field: changed})),))
        original(operations)

    monkeypatch.setattr(rig.series.state, "transact", interleave)
    assert (
        _poller(rig, authorizer).process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    )
    assert rig.series.attributes(header).get("authorizedVersionId") is None
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1042
    assert rig.series.attributes(intent)["state"] == IntentStatus.PUBLISHED


@pytest.mark.arch("§4")
def test_authorization_is_published_with_delay_only_to_its_queue(rig: SigningTestRig) -> None:
    document, intent, _ = _start(rig)
    queue = _authorize_queue(rig)
    assert rig.series.outbox.publish_pending(intent, SCOPE.environment)
    assert queue.delays() == (5,)
    authorizer = Mock()
    assert (
        _poller(rig, authorizer).process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    )
    authorizer.authorize.assert_not_called()
    message, delayed = queue.messages()
    assert delayed == message
    assert queue.delays() == (5, 5)
    assert message.resource_id == document
    assert message.intent_id == intent.sort_key.removeprefix("INTENT#")
    assert message not in rig.series.queue.messages()
    assert rig.series.process(intent) == OutboxEffectOutcome.IGNORED
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.RECONCILING
    )


@pytest.mark.arch("§7.1")
@pytest.mark.parametrize("marker", ["reconcileAlertedAt", "reconcileEscalatedAt"])
def test_poll_cannot_overwrite_a_marker_written_during_its_transaction(
    rig: SigningTestRig, monkeypatch: pytest.MonkeyPatch, marker: str
) -> None:
    document, intent, _ = _start(rig)
    header = document_header_key(document)
    authorizer = Mock()
    authorizer.authorize.return_value = _soap(rig.access_key(document))
    _ready(rig, intent)
    rig.series.clock.advance(timedelta(hours=24))
    original = rig.series.state.transact

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        if any(operation.key == intent for operation in operations):
            original((StatePatch(header, StateChanges(assign={marker: 10})),))
        original(operations)

    monkeypatch.setattr(rig.series.state, "transact", interleave)
    assert (
        _poller(rig, authorizer).process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    )
    assert rig.series.attributes(header)[marker] == 10
    assert "ReconcileOverdue" not in rig.series.observer.metrics
    assert "ReconcileEscalated" not in rig.series.observer.metrics


@pytest.mark.arch("§7.1")
@pytest.mark.parametrize(
    ("target", "field", "changed"),
    [
        ("header", "fiscalStatus", FiscalStatus.RETURNED),
        ("header", "revision", 2),
        ("header", "accessKey", "different-key"),
        ("intent", "version", 99),
    ],
)
def test_first_poll_checks_snapshot_before_marking_pending(
    rig: SigningTestRig,
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    field: str,
    changed: StateScalar,
) -> None:
    document, intent, _ = _start(rig, received=True)
    header = document_header_key(document)
    changed_key = header if target == "header" else intent
    authorizer = Mock()
    authorizer.authorize.return_value = _soap(rig.access_key(document))
    _ready(rig, intent)
    original = rig.series.state.transact

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        if any(operation.key == header for operation in operations):
            original((StatePatch(changed_key, StateChanges(assign={field: changed})),))
        original(operations)

    monkeypatch.setattr(rig.series.state, "transact", interleave)
    assert (
        _poller(rig, authorizer).process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    )
    assert rig.series.attributes(header)["fiscalStatus"] != FiscalStatus.AUTH_PENDING
    authorizer.authorize.assert_not_called()


@pytest.mark.arch("§5.1 §6.1 §7.1 §8")
def test_pending_authorization_concurrent_sale_preserves_poll_window(
    rig: SigningTestRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    document, intent, receiver = _start(rig, received=True)
    _ready(rig, intent)
    authorizer = _authorizer(_soap(rig.access_key(document), _entry(_signed_xml(rig, document))))
    store = rig.series.state
    original = store.transact

    def interleave(operations: tuple[StateOperation, ...]) -> None:
        monkeypatch.setattr(store, "transact", original)
        rig.series.admit(1043)
        original(operations)

    monkeypatch.setattr(store, "transact", interleave)
    outcome = _poller(rig, authorizer).process(intent, SCOPE.environment, 1, lane=DispatchLane.BULK)

    assert outcome == OutboxEffectOutcome.APPLIED
    events = store.query_strong(FEED_EVENTS, limit=100).items
    assert [event.attributes["fiscalStatus"] for event in events[-3:]] == [
        FiscalStatus.ACCEPTED,
        FiscalStatus.AUTH_PENDING,
        FiscalStatus.AUTHORIZED,
    ]
    authorizer.authorize.assert_called_once()
    receiver.receive.assert_called_once()


@pytest.mark.arch("§5.1 §7.1 §8")
@pytest.mark.parametrize("conflicts", [1, 2])
def test_pending_authorization_write_conflict_rechecks_once(
    rig: SigningTestRig, conflicts: int
) -> None:
    document, intent, receiver = _start(rig, received=True)
    _ready(rig, intent)
    authorizer = _authorizer(_soap(rig.access_key(document), _entry(_signed_xml(rig, document))))
    rig.series.arm_write_conflicts(conflicts)

    outcome = _poller(rig, authorizer).process(intent, SCOPE.environment, 1)

    if conflicts == 1:
        assert outcome == OutboxEffectOutcome.APPLIED
        authorizer.authorize.assert_called_once()
        return
    assert outcome == OutboxEffectOutcome.RETRY
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.SRI_RECEIVED
    )
    authorizer.authorize.assert_not_called()
    receiver.receive.assert_called_once()


@pytest.mark.arch("§7.3")
@pytest.mark.parametrize("invalid_digest", [True, False])
def test_saved_evidence_must_match_its_digest_and_signed_revision(
    rig: SigningTestRig,
    invalid_digest: bool,
) -> None:
    document, intent, _ = _start(rig)
    signed = _signed_xml(rig, document)
    wrong_revision = signed.replace(b"<ds:SignatureValue>", b"<ds:SignatureValue>other", 1)
    assert wrong_revision != signed
    evidence = etree.tostring(_entry(signed if invalid_digest else wrong_revision))
    digest = "invalid" if invalid_digest else sha256(evidence).hexdigest()
    rig.series.objects.put_if_absent(
        _authorized_key(rig, document),
        compress(evidence),
        tags={"sha256": digest, "recorded-at": rig.series.clock.now().isoformat()},
    )
    _ready(rig, intent)
    authorizer = Mock()
    with pytest.raises(ValueError, match="digest mismatch|not definitive"):
        _poller(rig, authorizer).process(intent, SCOPE.environment, 1)
    authorizer.authorize.assert_not_called()
    assert rig.series.attributes(intent)["state"] == IntentStatus.PUBLISHED
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1042


@pytest.mark.arch("§7.2")
def test_no_authorization_for_held_revision_advances_without_retransmitting(
    rig: SigningTestRig,
) -> None:
    document, intent, receiver = _start(rig)
    signed = _signed_xml(rig, document)
    authorizer = Mock()
    authorizer.authorize.return_value = _soap(
        rig.access_key(document),
        _entry(signed, "NO AUTORIZADO"),
    )
    _ready(rig, intent)
    assert (
        _poller(rig, authorizer).process(intent, SCOPE.environment, 1)
        == OutboxEffectOutcome.APPLIED
    )
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.NOT_AUTHORIZED
    )
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1043
    assert all(
        rig.series.attributes(key)["operation"] != DeliveryOperation.AUTHORIZED
        for key in rig.series.intents(document)
    )
    receiver.receive.assert_called_once()


@pytest.mark.arch("§5.1")
def test_poller_waits_thirty_seconds_then_doubles_without_reusing_receipt_slots(
    rig: SigningTestRig,
) -> None:
    document, intent, _ = _start(rig, received=True)
    queue = _authorize_queue(rig)
    authorizer = Mock()
    authorizer.authorize.return_value = _soap(rig.access_key(document))
    poller = _poller(rig, authorizer)
    _ready(rig, intent)
    before = rig.series.attributes(SERIES.counter)
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    assert queue.delays()[-1] == 30
    assert queue.messages()[-1].intent_id == intent.sort_key.removeprefix("INTENT#")
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    assert authorizer.authorize.call_count == 1
    rig.series.clock.advance(timedelta(seconds=30))
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    assert queue.delays()[-1] == 60
    assert queue.messages()[-1].intent_id == intent.sort_key.removeprefix("INTENT#")
    assert rig.series.attributes(SERIES.counter) == before
    partition = f"SOAP_LIMIT#{SCOPE.environment}#autorizacionComprobante"
    assert "holder" not in rig.series.attributes(StateKey(partition, "SLOT#0"))
    assert authorizer.authorize.call_count == 2


ONE_HOUR_MS = 3_600_000


def _advance_to(rig: SigningTestRig, instant: int) -> None:
    rig.series.clock.advance(timedelta(milliseconds=instant - epoch_ms(rig.series.clock.now())))


@pytest.mark.arch("§4")
def test_received_document_without_match_moves_to_reconciling(rig: SigningTestRig) -> None:
    document, intent, _ = _start(rig, received=True)
    header = document_header_key(document)
    received_at = rig.series.attributes(header)["authorizationBaseAt"]
    assert type(received_at) is int
    authorizer = _authorizer(_soap(rig.access_key(document)))
    _ready(rig, intent)

    assert _poller(rig, authorizer).process(intent, SCOPE.environment, 1) == (
        OutboxEffectOutcome.RETRY
    )

    attributes = rig.series.attributes(header)
    assert attributes["fiscalStatus"] == FiscalStatus.RECONCILING
    assert attributes["reconcileAlertAt"] == received_at + ONE_HOUR_MS
    events = rig.series.state.query_strong(FEED_EVENTS, limit=100).items
    assert tuple(event.attributes["fiscalStatus"] for event in events[-2:]) == (
        FiscalStatus.AUTH_PENDING,
        FiscalStatus.RECONCILING,
    )


@pytest.mark.arch("§5.1")
def test_backoff_polls_again_exactly_at_the_alert_time(rig: SigningTestRig) -> None:
    document, intent, _ = _start(rig)
    header = document_header_key(document)
    poller = _poller(rig, _authorizer(_soap(rig.access_key(document))))
    _ready(rig, intent)
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    alert_at = rig.series.attributes(header)["reconcileAlertAt"]
    assert type(alert_at) is int
    _advance_to(rig, alert_at - 10_000)

    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY

    assert rig.series.attributes(header)["nextAuthorizationAt"] == alert_at


@pytest.mark.arch("§5.1")
@pytest.mark.parametrize("deadline", ["reconcileAlertAt", "reconcileEscalateAt"])
def test_marked_document_keeps_rescheduling(rig: SigningTestRig, deadline: str) -> None:
    document, intent, _ = _start(rig)
    header = document_header_key(document)
    poller = _poller(rig, _authorizer(_soap(rig.access_key(document))))
    _ready(rig, intent)
    marked_at = rig.series.attributes(header)[deadline]
    assert type(marked_at) is int
    _advance_to(rig, marked_at)
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    marked = rig.series.attributes(header)
    next_poll, queries = marked["nextAuthorizationAt"], marked["authorizationQueries"]
    assert type(next_poll) is int and type(queries) is int
    _advance_to(rig, next_poll)

    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY

    attributes = rig.series.attributes(header)
    rescheduled = attributes["nextAuthorizationAt"]
    assert attributes["authorizationQueries"] == queries + 1
    assert type(rescheduled) is int and rescheduled > next_poll


@pytest.mark.arch("§8")
def test_authorization_transport_failure_opens_its_circuit(rig: SigningTestRig) -> None:
    _document, intent, _ = _start(rig)
    poller = _poller(rig, _authorizer(None))
    _ready(rig, intent)

    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY

    breaker = StateKey(f"SOAP_LIMIT#{SCOPE.environment}#autorizacionComprobante", "BREAKER")
    assert rig.series.attributes(breaker)["openUntil"] == epoch_ms(
        rig.series.clock.now() + timedelta(seconds=30)
    )


@pytest.mark.arch("§7.3")
def test_unclassified_authorization_emits_its_metric(rig: SigningTestRig) -> None:
    _document, intent, _ = _start(rig)
    poller = _poller(rig, _authorizer(_soap("fixture-other-key")))
    _ready(rig, intent)

    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY

    assert "UnclassifiedAuthorization" in rig.series.observer.metrics


@pytest.mark.arch("§7.3 §10.5")
@pytest.mark.parametrize("timestamp", ["2026-12-10T00:00:00Z", None])
def test_fiscal_authorization_time_is_distinct_from_local_recording_time(
    rig: SigningTestRig, timestamp: str | None
) -> None:
    document, intent, _receiver_client = _start(rig, received=True)
    entry = _entry(_signed_xml(rig, document))
    date = entry.find("fechaAutorizacion")
    assert date is not None
    if timestamp is None:
        entry.remove(date)
    else:
        date.text = timestamp
    authorizer = Mock()
    authorizer.authorize.return_value = _soap(rig.access_key(document), entry)
    _ready(rig, intent)

    assert (
        _poller(rig, authorizer).process(intent, SCOPE.environment, 1)
        == OutboxEffectOutcome.APPLIED
    )

    header = rig.series.attributes(document_header_key(document))
    assert header["sriAuthorizedAt"] == timestamp
    assert isinstance(header["authorizedAt"], str)


@pytest.mark.arch("§7.2")
@pytest.mark.arch("P-14")
def test_processing_receipt_advances_once_before_delayed_authorization(rig: SigningTestRig) -> None:
    _authorize_queue(rig)
    receiver = reception_sequence(rig)
    document, dispatch = _signed(rig)
    following = rig.series.admit(1043)
    original = rig.series.intents(following)

    def processing(*arguments: object) -> SriReception:
        rig.series.arm_write_conflicts(1)
        return SriReception(
            ReceptionStatus.RETURNED,
            (ReturnCode.ACCESS_KEY_PROCESSING,),
            b"fixture-processing",
            processing_key_verified=True,
        )

    receiver.receive.side_effect = processing
    assert rig.series.process(dispatch) == OutboxEffectOutcome.RETRY
    assert rig.series.intents(following) == original
    assert rig.series.process(dispatch) == OutboxEffectOutcome.APPLIED
    header = rig.series.attributes(document_header_key(document))
    assert header["fiscalStatus"] == FiscalStatus.RECONCILING
    assert header["authorizationHoldsTurn"] is False
    assert "reconcileAlertAt" in header and "reconcileEscalateAt" in header
    counter = rig.series.attributes(SERIES.counter)
    assert counter["nextToDispatch"] == 1043 and "inFlightSeq" not in counter
    assert len(rig.series.intents(following)) == len(original) + 1
    authorize_received(rig, document, 1)
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.AUTHORIZED
    )
    assert rig.series.attributes(SERIES.counter) == counter
    assert len(rig.series.intents(following)) == len(original) + 1
    receiver.receive.assert_called_once()


@pytest.mark.arch("§8")
def test_open_circuit_preserves_escalation_without_counting_a_query(rig: SigningTestRig) -> None:
    document, intent, receiver = _start(rig)
    authorizer = _authorizer(None)
    poller = _poller(rig, authorizer)
    _ready(rig, intent)
    rig.series.clock.advance(timedelta(hours=24))
    breaker = StateKey(f"SOAP_LIMIT#{SCOPE.environment}#autorizacionComprobante", "BREAKER")
    until = epoch_ms(rig.series.clock.now() + timedelta(minutes=2))
    rig.series.state.transact((StatePatch(breaker, StateChanges(assign={"openUntil": until}), ()),))

    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY

    header = rig.series.attributes(document_header_key(document))
    assert header["authorizationQueries"] == 0
    due = header["nextAuthorizationAt"]
    assert type(due) is int and until <= due < until + 5000
    assert rig.series.observer.metrics.count("ReconcileEscalated") == 1
    assert rig.series.observer.metrics.count("ReconcileOverdue") == 1
    authorizer.authorize.assert_not_called()
    receiver.receive.assert_called_once()


@pytest.mark.arch("§5.1 §8")
def test_receipt_timeout_and_authorization_outage_recover_without_resending(
    rig: SigningTestRig,
) -> None:
    document, intent, receiver = _start(rig)
    access = rig.access_key(document)
    authorizer = Mock()
    authorizer.authorize.side_effect = (
        None,
        None,
        _soap(access),
        _soap(access, _entry(_signed_xml(rig, document))),
    )
    poller = _poller(rig, authorizer)
    _ready(rig, intent)
    breaker = StateKey(f"SOAP_LIMIT#{SCOPE.environment}#autorizacionComprobante", "BREAKER")

    def retry(seconds: int) -> None:
        assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
        rig.series.clock.advance(timedelta(seconds=seconds))

    tuple(map(retry, (30, 60, 120)))
    assert rig.series.attributes(breaker)["recovering"] is True
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.APPLIED

    assert "openUntil" not in rig.series.attributes(breaker)
    assert (
        rig.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.AUTHORIZED
    )
    assert rig.series.attributes(SERIES.counter)["nextToDispatch"] == 1043
    assert authorizer.authorize.call_count == 4
    receiver.receive.assert_called_once()


@pytest.mark.arch("§5.1 §9")
def test_escalation_correlates_by_document_without_fiscal_or_storage_keys(
    rig: SigningTestRig, caplog: pytest.LogCaptureFixture
) -> None:
    document, intent, receiver = _start(rig)
    poller = _poller(rig, _authorizer(None))
    _ready(rig, intent)
    rig.series.clock.advance(timedelta(hours=24))
    assert poller.process(intent, SCOPE.environment, 1) == OutboxEffectOutcome.RETRY
    (alert,) = (
        vars(record)
        for record in caplog.records
        if record.msg == "Authorization reconciliation escalated"
    )
    assert alert["documentId"] == document
    assert {"accessKey", "issuerId", "signedKey", "requestKey", "resultKey"}.isdisjoint(alert)
    assert rig.access_key(document) not in str(alert)
    receiver.receive.assert_called_once()


def _reserve_earlier_poll(rig: SigningTestRig, document: str) -> None:
    series = rig.series
    limiter = SoapLimiter(series.state, series.clock, CERTIFICATION_LIMITS, series.observer)
    due = series.attributes(document_header_key(document))["nextAuthorizationAt"]
    assert type(due) is int
    earlier = DispatchPermit(
        DocumentProgress(SCOPE.target, "earlier", 1),
        "waiting",
        DispatchLane.BULK,
        AUTHORIZE_OPERATION,
        poll_due=due - 1,
    )
    assert limiter.acquire(earlier) is None


@pytest.mark.arch("§5.1 §8")
@pytest.mark.parametrize("lane", [DispatchLane.INTERACTIVE, DispatchLane.BULK])
@pytest.mark.parametrize("received", [True, False])
def test_local_quota_preserves_authorization_state_and_alerts(
    rig: SigningTestRig, lane: DispatchLane, received: bool
) -> None:
    rig.series.state.isolate_bulk = True
    document, intent, receiver = _start(rig, received=received)
    _ready(rig, intent)
    rig.series.clock.advance(timedelta(hours=24))
    instant = epoch_ms(rig.series.clock.now())
    partition = f"SOAP_LIMIT#{SCOPE.environment}#{AUTHORIZE_OPERATION}"
    rate = StateKey(partition, f"SHARD#0#{instant // SECOND_MS}")
    rig.series.state.transact(
        (
            StatePatch(
                rate, StateChanges(assign={"calls": CERTIFICATION_LIMITS.environment_rate}), ()
            ),
        )
    )
    if lane == DispatchLane.BULK:
        _reserve_earlier_poll(rig, document)
        rig.series.clock.advance(timedelta(seconds=1))
    authorizer = _authorizer(_soap(rig.access_key(document), _entry(_signed_xml(rig, document))))
    poller = _poller(rig, authorizer)

    assert poller.process(intent, SCOPE.environment, 1, lane=lane) == OutboxEffectOutcome.RETRY
    header = rig.series.attributes(document_header_key(document))
    expected = FiscalStatus.AUTH_PENDING if received else FiscalStatus.RECONCILING
    assert header["fiscalStatus"] == expected
    assert header.get("authorizationQueries", 0) == 0
    assert rig.series.observer.metrics.count("ReconcileEscalated") == int(not received)
    assert rig.series.observer.metrics.count("ReconcileOverdue") == int(not received)
    authorizer.authorize.assert_not_called()
    receiver.receive.assert_called_once()
