from hashlib import sha256
from json import dumps
from unittest.mock import Mock

import pytest

from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.composition.intent_batch import consume
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.messaging.message_visibility import MessageVisibility
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

INTENT = StateKey("DOC#document", "INTENT#intent")
ENVIRONMENT = FiscalEnvironment.CERTIFICATION
QUEUE_ARN = "arn:aws:sqs:us-east-1:123456789012:fixture"
RECEIPT_HANDLE = "fixture-receipt"


@pytest.fixture
def runtime() -> Runtime:
    store = MemoryStateStore()
    _save_intent(store, 1)
    observer = RecordingTransitionObserver()
    return Mock(spec=Runtime, store=store, environment=ENVIRONMENT, observer=observer)


def _save_intent(
    store: MemoryStateStore, version: int, state: IntentStatus = IntentStatus.PUBLISHED
) -> None:
    store.transact(
        (
            StatePut(
                StateItem(
                    INTENT,
                    {
                        "issuerId": "issuer",
                        "resourceId": "document",
                        "intentId": "intent",
                        "fiscalEnvironment": ENVIRONMENT,
                        "state": state,
                        "revision": 1,
                        "version": version,
                    },
                )
            ),
        )
    )


def _batch(issuer: str = "issuer", *, receive_count: int = 2) -> dict[str, JsonValue]:
    body = dumps({"issuerId": issuer, "resourceId": "document", "intentId": "intent"})
    return {
        "Records": [
            {
                "messageId": "message",
                "body": body,
                "attributes": {"ApproximateReceiveCount": str(receive_count)},
                "eventSourceARN": QUEUE_ARN,
                "receiptHandle": RECEIPT_HANDLE,
            }
        ]
    }


@pytest.mark.arch("§8")
@pytest.mark.parametrize("version_changes", [False, True])
def test_consume_retries_if_progress_was_not_persisted(
    runtime: Runtime,
    version_changes: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logger = Mock()
    monkeypatch.setattr("invoicing.composition.intent_batch.LOGGER", logger)

    def retry(intent: OutboxIntent) -> OutboxEffectOutcome:
        if version_changes:
            assert isinstance(runtime.store, MemoryStateStore)
            _save_intent(runtime.store, 2)
        return OutboxEffectOutcome.RETRY

    expected = [] if version_changes else [{"itemIdentifier": "message"}]
    assert consume(
        runtime, _batch(receive_count=3), retry, visibility=Mock(spec=MessageVisibility)
    ) == {"batchItemFailures": expected}
    logger.info.assert_called_once_with(
        "intent_processed",
        extra={
            "messageId": "message",
            "intentIdHash": sha256(b"intent").hexdigest()[:12],
            "operation": INVOICE_OPERATION,
            "ApproximateReceiveCount": 3,
            "result": "RETRY",
        },
    )


@pytest.mark.arch("§9")
def test_consume_ignores_a_message_from_another_issuer(runtime: Runtime) -> None:
    process = Mock()
    assert consume(runtime, _batch("other"), process, visibility=Mock(spec=MessageVisibility)) == {
        "batchItemFailures": []
    }
    process.assert_not_called()


@pytest.mark.arch("§8 §11")
def test_consume_reports_exception_as_a_batch_failure(runtime: Runtime) -> None:
    process = Mock(side_effect=RuntimeError("fixture"))
    assert consume(runtime, _batch(), process, visibility=Mock(spec=MessageVisibility)) == {
        "batchItemFailures": [{"itemIdentifier": "message"}],
    }
    assert isinstance(runtime.observer, RecordingTransitionObserver)
    assert runtime.observer.metrics == ["IntentConsumerFailure"]


@pytest.mark.arch("§7.1 §8 §11")
@pytest.mark.parametrize("confirmed", [True, False], ids=["confirmed", "pending"])
def test_consume_reprocesses_a_message_delivered_before_publication_was_confirmed(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch, confirmed: bool
) -> None:
    assert isinstance(runtime.store, MemoryStateStore)
    store = runtime.store
    _save_intent(store, 1, IntentStatus.CLAIMED)
    logger = Mock()
    monkeypatch.setattr("invoicing.composition.intent_batch.LOGGER", logger)

    def receive(intent: OutboxIntent) -> OutboxEffectOutcome:
        if intent.state == IntentStatus.CLAIMED:
            if confirmed:
                _save_intent(store, 2)
            return OutboxEffectOutcome.PUBLICATION_PENDING
        assert intent.state == IntentStatus.PUBLISHED and intent.version == 2
        return OutboxEffectOutcome.APPLIED

    process = Mock(side_effect=receive)
    response = consume(runtime, _batch(), process, visibility=Mock(spec=MessageVisibility))

    expected_failure = [] if confirmed else [{"itemIdentifier": "message"}]
    assert response == {"batchItemFailures": expected_failure}
    assert process.call_count == (2 if confirmed else 1)
    logger.info.assert_called_once()
    assert logger.info.call_args.args == ("intent_processed",)
    expected_outcome = (
        OutboxEffectOutcome.APPLIED if confirmed else OutboxEffectOutcome.PUBLICATION_PENDING
    )
    assert logger.info.call_args.kwargs["extra"]["result"] == expected_outcome
    assert isinstance(runtime.observer, RecordingTransitionObserver)
    assert runtime.observer.metrics == ["IntentPublicationPending"]


@pytest.mark.arch("§7.1 §8 §11")
@pytest.mark.parametrize("receive_count", [1, 2], ids=["first", "repeated"])
def test_consume_shortens_visibility_of_a_first_pending_delivery(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch, receive_count: int
) -> None:
    assert isinstance(runtime.store, MemoryStateStore)
    _save_intent(runtime.store, 1, IntentStatus.CLAIMED)
    logger = Mock()
    monkeypatch.setattr("invoicing.composition.intent_batch.LOGGER", logger)
    visibility = Mock(spec=MessageVisibility)
    process = Mock(return_value=OutboxEffectOutcome.PUBLICATION_PENDING)

    response = consume(runtime, _batch(receive_count=receive_count), process, visibility=visibility)

    assert response == {"batchItemFailures": [{"itemIdentifier": "message"}]}
    fields = logger.info.call_args.kwargs["extra"]
    if receive_count == 1:
        visibility.postpone.assert_called_once()
        source, receipt_handle, seconds = visibility.postpone.call_args.args
        assert (source, receipt_handle) == (QUEUE_ARN, RECEIPT_HANDLE)
        assert seconds in (1, 2)
        assert fields["visibilityDelayS"] == seconds
    if receive_count == 2:
        visibility.postpone.assert_not_called()
        assert "visibilityDelayS" not in fields


@pytest.mark.arch("§8")
@pytest.mark.parametrize(
    ("receive_count", "persisted", "shortened"),
    [(1, False, True), (2, False, True), (3, False, False), (1, True, False)],
)
def test_consume_shortens_visibility_of_early_unpersisted_retries(
    runtime: Runtime, receive_count: int, persisted: bool, shortened: bool
) -> None:
    visibility = Mock(spec=MessageVisibility)

    def retry(intent: OutboxIntent) -> OutboxEffectOutcome:
        if persisted:
            assert isinstance(runtime.store, MemoryStateStore)
            _save_intent(runtime.store, 2)
        return OutboxEffectOutcome.RETRY

    failures = consume(runtime, _batch(receive_count=receive_count), retry, visibility=visibility)
    assert failures == {"batchItemFailures": [] if persisted else [{"itemIdentifier": "message"}]}
    if shortened:
        visibility.postpone.assert_called_once()
        source, receipt, delay = visibility.postpone.call_args.args
        assert (source, receipt) == (QUEUE_ARN, RECEIPT_HANDLE)
        assert delay in (1, 2)
        return
    visibility.postpone.assert_not_called()


@pytest.mark.arch("§7.1 §8")
@pytest.mark.parametrize(
    ("initial", "confirmed", "acknowledge"),
    [
        (IntentStatus.CLAIMED, True, False),
        (IntentStatus.PUBLISHED, True, False),
        (IntentStatus.PUBLISHED, False, True),
    ],
    ids=["first-publication", "republication", "deferred-after-expired-lease"],
)
def test_retry_distinguishes_publication_from_persisted_work(
    runtime: Runtime, initial: IntentStatus, confirmed: bool, acknowledge: bool
) -> None:
    assert isinstance(runtime.store, MemoryStateStore)
    store = runtime.store
    recorded = int(initial == IntentStatus.PUBLISHED)
    before = StateChanges(
        assign={"state": initial, "publishing": bool(recorded), "publishCount": recorded}
    )
    store.transact((StatePatch(INTENT, before),))
    visibility = Mock(spec=MessageVisibility)

    def retry(intent: OutboxIntent) -> OutboxEffectOutcome:
        changes = StateChanges(
            assign={
                "state": IntentStatus.PUBLISHED,
                "version": intent.next_version,
                "publishCount": recorded + int(confirmed),
            },
            remove=frozenset({"publishing"}),
        )
        store.transact((StatePatch(INTENT, changes),))
        return OutboxEffectOutcome.RETRY

    receipt = consume(runtime, _batch(receive_count=1), retry, visibility=visibility)
    assert receipt["batchItemFailures"] == ([] if acknowledge else [{"itemIdentifier": "message"}])
    assert visibility.postpone.call_count == int(not acknowledge)
