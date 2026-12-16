from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from math import ceil

from invoicing.application.admission.admission_records import BATCH_PREFIX, DOCUMENT_PREFIX
from invoicing.application.authorization.authorization_settings import AUTHORIZATION_OPERATION
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.document_effects import IMPORT_OPERATION, INVOICE_OPERATION
from invoicing.application.due_index import DUE_ATTRIBUTES, DUE_TIME, epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import (
    INTENT_PREFIX,
    MAX_BACKOFF_POWER,
    MISSED_DELIVERIES,
    PUBLISHING,
    RESUME_AT,
    OutboxIntent,
)
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.domain.batch_row import is_batch_row
from invoicing.domain.dispatch.dispatch_lane import DispatchLane, lane_for
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.messaging.queue import Queue
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.write_conflict import WriteConflict

MILLIS_PER_SECOND = 1000
MAX_QUEUE_DELAY_SECONDS = 900


class OutboxPublisher:
    def __init__(
        self,
        store: StateStore,
        queue: Queue,
        clock: Clock,
        timing: OutboxTiming,
        *,
        observer: TransitionObserver,
        authorization_queue: Queue | None = None,
        delivery_queue: Queue | None = None,
        import_queue: Queue | None = None,
        bulk_queue: Queue | None = None,
    ) -> None:
        self._store = store
        self._queue = queue
        self._bulk_queue = bulk_queue
        self._import_queue = import_queue
        self._authorization_queue = authorization_queue
        self._delivery_queue = delivery_queue
        self._clock = clock
        self._timing = timing
        self._observer = observer

    def publish_pending(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        intent = self._read(key, environment)
        return intent is not None and intent.state == IntentStatus.PENDING and self._publish(intent)

    def reconcile(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        intent = self._read(key, environment)
        now = epoch_ms(self._clock.now())
        if intent is None or intent.due_at is None or intent.due_at > now:
            return False
        match intent.state:
            case IntentStatus.PENDING:
                return self._publish(intent)
            case IntentStatus.CLAIMED:
                if not self._reset_claim(intent, now):
                    return False
                return self.publish_pending(key, environment)
            case IntentStatus.PUBLISHED:
                if _bulk_dispatch(intent) and intent.resume_at != intent.due_at:
                    intent = replace(intent, missed=min(intent.missed + 1, MAX_BACKOFF_POWER))
                return self._publish(intent)
            case _:
                return False

    def complete_effect(
        self,
        key: StateKey,
        environment: FiscalEnvironment,
        revision: int,
        effect: tuple[StateOperation, ...],
    ) -> OutboxEffectOutcome:
        return self.apply_effect(key, environment, revision, lambda intent: OutboxEffect(effect))

    def apply_effect(
        self,
        key: StateKey,
        environment: FiscalEnvironment,
        revision: int,
        prepare: Callable[[OutboxIntent], OutboxEffect],
        *,
        operation: str | None = None,
    ) -> OutboxEffectOutcome:
        intent = self._read(key, environment)
        if (
            intent is None
            or intent.revision != revision
            or (operation is not None and intent.operation != operation)
        ):
            return OutboxEffectOutcome.IGNORED
        if intent.state == IntentStatus.DONE:
            return OutboxEffectOutcome.ALREADY_DONE
        if intent.state == IntentStatus.CLAIMED or self._publish_lease_is_open(intent):
            return OutboxEffectOutcome.PUBLICATION_PENDING
        if intent.state != IntentStatus.PUBLISHED:
            return OutboxEffectOutcome.RETRY
        effect = prepare(intent)
        if effect.retry_at is not None:
            return self._defer_effect(intent, effect)
        done = IntentStatus.apply(
            Transition(intent.state, IntentStatus.DONE, TransitionCause.EFFECT_TRANSACTION),
            self._observer,
        )
        completed = StateChanges(
            assign={"state": done, "version": intent.next_version},
            remove=DUE_ATTRIBUTES | {PUBLISHING},
        )
        if self._apply_operations(StatePatch(key, completed, (intent.condition(),)), effect):
            return OutboxEffectOutcome.APPLIED
        return OutboxEffectOutcome.RETRY

    def _defer_effect(self, intent: OutboxIntent, effect: OutboxEffect) -> OutboxEffectOutcome:
        if (
            intent.resume_at is not None
            and intent.resume_at == effect.retry_at
            and intent.resume_at > epoch_ms(self._clock.now())
            and not effect.operations
            and effect.after_commit is None
        ):
            return OutboxEffectOutcome.RETRY
        deferred = StateChanges(
            assign={
                "version": intent.next_version,
                DUE_TIME: effect.retry_at,
                **(
                    {MISSED_DELIVERIES: 0, RESUME_AT: effect.retry_at}
                    if _bulk_dispatch(intent)
                    else {}
                ),
            },
            remove=frozenset({PUBLISHING}),
        )
        retry = replace(
            intent, version=intent.next_version, due_at=effect.retry_at, publishing=False, missed=0
        )

        def after_commit() -> None:
            if effect.after_commit is not None:
                effect.after_commit()
            if retry.operation not in DeliveryOperation:
                self._publish(retry)

        self._apply_operations(
            StatePatch(intent.key, deferred, (intent.condition(),)),
            replace(effect, after_commit=after_commit),
        )
        return OutboxEffectOutcome.RETRY

    def _apply_operations(self, intent: StatePatch, effect: OutboxEffect) -> bool:
        if not self._transact((intent, *effect.operations)):
            return False
        if effect.after_commit is not None:
            effect.after_commit()
        return True

    def _publish_lease_is_open(self, intent: OutboxIntent) -> bool:
        return intent.publishing and (
            intent.due_at is None or intent.due_at > epoch_ms(self._clock.now())
        )

    def _read(self, key: StateKey, environment: FiscalEnvironment) -> OutboxIntent | None:
        if not key.partition_key.startswith(
            (DOCUMENT_PREFIX, BATCH_PREFIX)
        ) or not key.sort_key.startswith(INTENT_PREFIX):
            return None
        stored = self._store.get_strong(key)
        return OutboxIntent.read(stored, environment) if stored is not None else None

    def _reset_claim(self, intent: OutboxIntent, now: int) -> bool:
        pending = IntentStatus.apply(
            Transition(intent.state, IntentStatus.PENDING, TransitionCause.CLAIM_EXPIRED),
            self._observer,
        )
        return self._update(
            intent,
            StateChanges(
                assign={
                    "state": pending,
                    "version": intent.next_version,
                    DUE_TIME: now,
                }
            ),
        )

    def _publish(self, intent: OutboxIntent) -> bool:
        publication = self._publication(intent)
        if publication is None:
            return False
        redrive = intent.state == IntentStatus.PUBLISHED
        lease = (
            intent.state
            if redrive
            else IntentStatus.apply(Transition(intent.state, IntentStatus.CLAIMED), self._observer)
        )
        cause = TransitionCause.REPUBLISH_WITH_INCREMENT if redrive else TransitionCause.STANDARD
        published = IntentStatus.apply(
            Transition(lease, IntentStatus.PUBLISHED, cause), self._observer
        )
        queue, delay = publication
        leased_until = epoch_ms(
            self._clock.now() + timedelta(seconds=delay) + self._timing.claim_timeout
        )
        claimed = StateChanges(
            assign={
                "version": intent.next_version,
                DUE_TIME: leased_until,
                PUBLISHING: redrive,
                **({} if redrive else {"state": lease}),
            }
        )
        if not self._update(intent, claimed):
            return False
        if delay:
            queue.publish(intent.message, delay_seconds=delay)
        else:
            queue.publish(intent.message)
        locked = replace(intent, state=lease, version=intent.next_version, due_at=leased_until)
        return self._finalize_publication(locked, published, delay)

    def _publication(self, intent: OutboxIntent) -> tuple[Queue, int] | None:
        if intent.operation == IMPORT_OPERATION:
            return (self._import_queue, 0) if self._import_queue is not None else None
        if intent.operation in DeliveryOperation:
            delivery = self._delivery_queue
            return (delivery, 0) if delivery is not None else None
        authorization = intent.operation == AUTHORIZATION_OPERATION
        queue = self._authorization_queue if authorization else self._queue
        if (
            not authorization
            and lane_for(intent.message.resource_id, DispatchLane.INTERACTIVE) == DispatchLane.BULK
        ):
            queue = self._bulk_queue
        if queue is None or (authorization and intent.due_at is None):
            return None
        if intent.due_at is None or (not authorization and intent.state != IntentStatus.PUBLISHED):
            return queue, 0
        remaining = intent.due_at - epoch_ms(self._clock.now())
        delay = max(0, ceil(remaining / MILLIS_PER_SECOND))
        return (queue, delay) if delay <= MAX_QUEUE_DELAY_SECONDS else None

    def _finalize_publication(
        self, locked: OutboxIntent, published: IntentStatus, delay: int
    ) -> bool:
        deadline = epoch_ms(
            self._clock.now()
            + timedelta(seconds=delay)
            + self._timing.published_timeout * (1 << locked.missed)
        )
        sent = StateChanges(
            assign={
                "state": published,
                "version": locked.next_version,
                DUE_TIME: deadline,
                **({MISSED_DELIVERIES: locked.missed} if locked.missed else {}),
            },
            increment={"publishCount": 1},
            remove=frozenset({PUBLISHING}),
        )
        return self._update(locked, sent)

    def _update(self, intent: OutboxIntent, changes: StateChanges) -> bool:
        return self._transact((StatePatch(intent.key, changes, (intent.condition(),)),))

    def _transact(self, operations: tuple[StateOperation, ...]) -> bool:
        try:
            self._store.transact(operations)
        except (PreconditionFailed, WriteConflict):
            return False
        return True


def _bulk_dispatch(intent: OutboxIntent) -> bool:
    return intent.operation == INVOICE_OPERATION and is_batch_row(intent.message.resource_id)
