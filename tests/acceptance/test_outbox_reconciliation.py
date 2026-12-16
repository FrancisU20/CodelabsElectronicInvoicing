import json
from datetime import UTC, datetime, timedelta

import pytest

from invoicing.application.admission.admission_reconciler import AdmissionReconciler
from invoicing.application.due_index import due_shard, epoch_ms
from invoicing.application.due_reconciler import DueReconciler
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.ports.messaging.intent_message import IntentMessage
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateOperation, StateStore
from tests.acceptance.test_invoice_admission import BODY, SCOPE, _client
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_delivery_queue import MemoryDeliveryQueue
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_queue import MemoryQueue
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

TIMING = OutboxTiming(timedelta(seconds=5), timedelta(minutes=1))


def _open_intent(state: StateStore, clock: MemoryClock, journal: ObjectStore) -> StateItem:
    accepted = _client(journal, state, MemoryFaultInjector(), clock).post(
        SCOPE, "request-alpha", BODY
    )
    assert accepted.status_code == 202
    identifier = json.loads(accepted.body)["id"]
    (intent,) = state.query_strong(
        StateRange(f"DOC#{identifier}", "INTENT#", "INTENT#~"), limit=2
    ).items
    return intent


@pytest.mark.arch("§7.1")
@pytest.mark.arch("§17 P-03")
@pytest.mark.parametrize("failure", ["dlq", "expired"])
def test_reconciler_republishes_unfinished_delivery_and_applies_local_effect_once(
    failure: str,
) -> None:
    state = MemoryStateStore()
    journal = MemoryObjectStore()
    clock = MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))
    queue = MemoryDeliveryQueue()
    outbox = OutboxPublisher(state, queue, clock, TIMING, observer=RecordingTransitionObserver())
    candidate = _open_intent(state, clock, journal)
    header_key = StateKey(candidate.key.partition_key, "HEADER")
    assert not outbox.publish_pending(header_key, SCOPE.environment)
    assert outbox.publish_pending(candidate.key, SCOPE.environment)
    (first,) = queue.messages()
    if failure == "dlq":
        queue.dead_letter()
        assert queue.dead_letters() == (first,)
    else:
        queue.expire()
        assert queue.dead_letters() == ()
    clock.advance(TIMING.published_timeout)
    admissions = AdmissionReconciler(
        state, journal, clock, MemoryFaultInjector(), observer=RecordingTransitionObserver()
    )
    reconciler = DueReconciler(state, admissions, outbox, clock)
    shard = due_shard(SCOPE.environment, first.intent_id)
    assert reconciler.reconcile_shard(SCOPE.environment, shard) == (1, None)
    assert queue.receive() == first and queue.messages() == (first, first)

    _complete_once(state, outbox, candidate.key, header_key)

    clock.advance(TIMING.published_timeout)
    assert reconciler.reconcile_shard(SCOPE.environment, shard) == (0, None)
    assert not state.query_due(shard, epoch_ms(clock.now()), None).keys
    assert queue.messages() == (first, first)


def _complete_once(
    state: StateStore, outbox: OutboxPublisher, key: StateKey, header_key: StateKey
) -> None:
    published = state.get_strong(key)
    assert published is not None
    assert (
        published.attributes["state"] == "PUBLISHED" and published.attributes["publishCount"] == 2
    )
    changes = StateChanges(increment={"localEffectCount": 1})
    blocked = StatePatch(header_key, changes, (StateCondition(item_exists=False),))
    assert (
        outbox.complete_effect(key, SCOPE.environment, 1, (blocked,)) == OutboxEffectOutcome.RETRY
    )
    assert state.get_strong(key) == published
    effect = StatePatch(header_key, changes)
    assert (
        outbox.complete_effect(key, SCOPE.environment, 1, (effect,)) == OutboxEffectOutcome.APPLIED
    )
    assert (
        outbox.complete_effect(key, SCOPE.environment, 1, (effect,))
        == OutboxEffectOutcome.ALREADY_DONE
    )
    header = state.get_strong(header_key)
    done = state.get_strong(key)
    assert header is not None and header.attributes["localEffectCount"] == 1
    assert done is not None and done.attributes["state"] == "DONE"


@pytest.mark.arch("§7.1 §8")
@pytest.mark.parametrize(
    ("retry_ms", "queued_delay"),
    [(899_001, 900), (900_001, None)],
    ids=["within-sqs-limit", "reconciler-only"],
)
def test_deferral_keeps_reconciler_as_fallback_after_the_scheduled_delivery(
    retry_ms: int, queued_delay: int | None
) -> None:
    state = MemoryStateStore()
    clock = MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))
    queue = MemoryQueue()
    outbox = OutboxPublisher(state, queue, clock, TIMING, observer=RecordingTransitionObserver())
    intent = _open_intent(state, clock, MemoryObjectStore())
    assert outbox.publish_pending(intent.key, SCOPE.environment)
    (original,) = queue.messages()
    retry_at = epoch_ms(clock.now()) + retry_ms

    outcome = outbox.apply_effect(
        intent.key, SCOPE.environment, 1, lambda _intent: OutboxEffect(retry_at=retry_at)
    )

    assert outcome == OutboxEffectOutcome.RETRY
    if queued_delay is None:
        assert queue.delays() == (0,)
        clock.advance(timedelta(milliseconds=retry_ms - 1))
        assert not outbox.reconcile(intent.key, SCOPE.environment)
        clock.advance(timedelta(milliseconds=1))
    else:
        assert queue.messages() == (original, original)
        assert queue.delays() == (0, queued_delay)
        clock.advance(timedelta(seconds=queued_delay))
        assert not outbox.reconcile(intent.key, SCOPE.environment)
        clock.advance(TIMING.published_timeout)
    assert outbox.reconcile(intent.key, SCOPE.environment)
    assert queue.messages()[-1] == original


@pytest.mark.arch("§7.1")
def test_outbox_recovers_expired_claim_after_queue_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    state = MemoryStateStore()
    journal = MemoryObjectStore()
    clock = MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))
    queue = MemoryDeliveryQueue()
    outbox = OutboxPublisher(state, queue, clock, TIMING, observer=RecordingTransitionObserver())
    intent = _open_intent(state, clock, journal)
    real_publish = queue.publish

    def unavailable(_message: IntentMessage) -> None:
        raise RuntimeError("synthetic queue failure")

    monkeypatch.setattr(queue, "publish", unavailable)
    with pytest.raises(RuntimeError, match="synthetic queue failure"):
        outbox.publish_pending(intent.key, SCOPE.environment)
    leased = state.get_strong(intent.key)
    assert leased is not None and leased.attributes["state"] == "CLAIMED"
    assert not queue.messages()
    monkeypatch.setattr(queue, "publish", real_publish)
    assert not outbox.reconcile(intent.key, SCOPE.environment)
    clock.advance(TIMING.claim_timeout)

    assert outbox.reconcile(intent.key, SCOPE.environment)

    published = state.get_strong(intent.key)
    assert published is not None and published.attributes["state"] == "PUBLISHED"
    assert published.attributes["publishCount"] == 1
    assert queue.receive().intent_id == intent.attributes["intentId"]


@pytest.mark.arch("§7.1")
def test_outbox_returns_retry_when_delivery_precedes_publish_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = MemoryStateStore()
    clock = MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))
    queue = MemoryDeliveryQueue()
    outbox = OutboxPublisher(state, queue, clock, TIMING, observer=RecordingTransitionObserver())
    intent = _open_intent(state, clock, MemoryObjectStore())
    header_key = StateKey(intent.key.partition_key, "HEADER")
    effect = (StatePatch(header_key, StateChanges(increment={"localEffectCount": 1})),)
    publish = queue.publish

    def deliver_immediately(message: IntentMessage) -> None:
        publish(message)
        assert (
            outbox.complete_effect(intent.key, SCOPE.environment, 1, effect)
            == OutboxEffectOutcome.PUBLICATION_PENDING
        )

    monkeypatch.setattr(queue, "publish", deliver_immediately)

    assert outbox.publish_pending(intent.key, SCOPE.environment)
    clock.advance(TIMING.published_timeout)
    assert outbox.reconcile(intent.key, SCOPE.environment)
    published = state.get_strong(intent.key)
    assert published is not None and published.attributes["publishCount"] == 2
    assert len(queue.messages()) == 2
    assert (
        outbox.complete_effect(intent.key, SCOPE.environment, 1, effect)
        == OutboxEffectOutcome.APPLIED
    )
    header = state.get_strong(header_key)
    assert header is not None and header.attributes["localEffectCount"] == 1


@pytest.mark.arch("§7.1")
def test_local_effect_can_complete_after_failed_republication_lease_expires(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = MemoryStateStore()
    clock = MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))
    queue = MemoryDeliveryQueue()
    outbox = OutboxPublisher(state, queue, clock, TIMING, observer=RecordingTransitionObserver())
    intent = _open_intent(state, clock, MemoryObjectStore())
    assert outbox.publish_pending(intent.key, SCOPE.environment)
    assert queue.receive().intent_id == intent.attributes["intentId"]
    clock.advance(TIMING.published_timeout)

    def unavailable(_message: IntentMessage) -> None:
        raise RuntimeError("synthetic redrive failure")

    monkeypatch.setattr(queue, "publish", unavailable)
    with pytest.raises(RuntimeError, match="synthetic redrive failure"):
        outbox.reconcile(intent.key, SCOPE.environment)
    header_key = StateKey(intent.key.partition_key, "HEADER")
    effect: tuple[StateOperation, ...] = (
        StatePatch(header_key, StateChanges(increment={"localEffectCount": 1})),
    )
    assert (
        outbox.complete_effect(intent.key, SCOPE.environment, 1, effect)
        == OutboxEffectOutcome.PUBLICATION_PENDING
    )
    clock.advance(TIMING.claim_timeout)

    assert (
        outbox.complete_effect(intent.key, SCOPE.environment, 1, effect)
        == OutboxEffectOutcome.APPLIED
    )
    completed = state.get_strong(intent.key)
    assert completed is not None and completed.attributes["publishCount"] == 1
    assert {"dueAt", "dueShard", "publishing"}.isdisjoint(completed.attributes)


@pytest.mark.arch("§7.1")
@pytest.mark.parametrize("republish", [False, True])
def test_local_effect_applies_once_when_two_deliveries_race(
    monkeypatch: pytest.MonkeyPatch, republish: bool
) -> None:
    state = MemoryStateStore()
    clock = MemoryClock(datetime(2026, 12, 10, tzinfo=UTC))
    outbox = OutboxPublisher(
        state, MemoryDeliveryQueue(), clock, TIMING, observer=RecordingTransitionObserver()
    )
    intent = _open_intent(state, clock, MemoryObjectStore())
    assert outbox.publish_pending(intent.key, SCOPE.environment)
    header_key = StateKey(intent.key.partition_key, "HEADER")
    effect = (StatePatch(header_key, StateChanges(increment={"localEffectCount": 1})),)
    strong_read = state.get_strong

    def interleave(key: StateKey) -> StateItem | None:
        snapshot = strong_read(key)
        if key == intent.key:
            monkeypatch.setattr(state, "get_strong", strong_read)
            if republish:
                clock.advance(TIMING.published_timeout)
                assert outbox.reconcile(intent.key, SCOPE.environment)
            else:
                assert (
                    outbox.complete_effect(key, SCOPE.environment, 1, effect)
                    == OutboxEffectOutcome.APPLIED
                )
        return snapshot

    monkeypatch.setattr(state, "get_strong", interleave)

    assert (
        outbox.complete_effect(intent.key, SCOPE.environment, 1, effect)
        == OutboxEffectOutcome.RETRY
    )
    if republish:
        assert (
            outbox.complete_effect(intent.key, SCOPE.environment, 1, effect)
            == OutboxEffectOutcome.APPLIED
        )
    header = state.get_strong(header_key)
    assert header is not None and header.attributes["localEffectCount"] == 1
    assert (
        outbox.complete_effect(intent.key, SCOPE.environment, 1, effect)
        == OutboxEffectOutcome.ALREADY_DONE
    )
