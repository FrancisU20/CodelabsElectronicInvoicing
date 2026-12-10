from dataclasses import replace

from invoicing.application.due_index import DUE_ATTRIBUTES, DUE_TIME, epoch_ms
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import (
    DOCUMENT_PREFIX,
    INTENT_PREFIX,
    PUBLISHING,
    OutboxIntent,
)
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.messaging.queue import Queue
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.write_conflict import WriteConflict


class OutboxPublisher:
    def __init__(self, store: StateStore, queue: Queue, clock: Clock, timing: OutboxTiming) -> None:
        self._store = store
        self._queue = queue
        self._clock = clock
        self._timing = timing

    def publish_pending(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        intent = self._read(key, environment)
        return (
            intent is not None
            and intent.state == IntentStatus.PENDING
            and self._publish(intent, IntentStatus.CLAIMED)
        )

    def reconcile(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        intent = self._read(key, environment)
        now = epoch_ms(self._clock.now())
        if intent is None or intent.due_at is None or intent.due_at > now:
            return False
        match intent.state:
            case IntentStatus.PENDING:
                return self._publish(intent, IntentStatus.CLAIMED)
            case IntentStatus.CLAIMED:
                if not self._reset_claim(intent, now):
                    return False
                return self.publish_pending(key, environment)
            case IntentStatus.PUBLISHED:
                return self._publish(intent, IntentStatus.PUBLISHED)
            case _:
                return False

    def complete_effect(
        self,
        key: StateKey,
        environment: FiscalEnvironment,
        revision: int,
        effect: tuple[StateOperation, ...],
    ) -> OutboxEffectOutcome:
        intent = self._read(key, environment)
        if intent is None or intent.revision != revision:
            return OutboxEffectOutcome.IGNORED
        if intent.state == IntentStatus.DONE:
            return OutboxEffectOutcome.ALREADY_DONE
        if intent.state != IntentStatus.PUBLISHED or self._publish_lease_is_open(intent):
            return OutboxEffectOutcome.RETRY
        completed = StateChanges(
            assign={"state": IntentStatus.DONE, "version": intent.next_version},
            remove=DUE_ATTRIBUTES | {PUBLISHING},
        )
        if self._transact((StatePatch(key, completed, (intent.condition(),)), *effect)):
            return OutboxEffectOutcome.APPLIED
        return OutboxEffectOutcome.RETRY

    def _publish_lease_is_open(self, intent: OutboxIntent) -> bool:
        return intent.publishing and (
            intent.due_at is None or intent.due_at > epoch_ms(self._clock.now())
        )

    def _read(self, key: StateKey, environment: FiscalEnvironment) -> OutboxIntent | None:
        if not key.partition_key.startswith(DOCUMENT_PREFIX) or not key.sort_key.startswith(
            INTENT_PREFIX
        ):
            return None
        stored = self._store.get_strong(key)
        return OutboxIntent.read(stored, environment) if stored is not None else None

    def _reset_claim(self, intent: OutboxIntent, now: int) -> bool:
        return self._update(
            intent,
            StateChanges(
                assign={
                    "state": IntentStatus.PENDING,
                    "version": intent.next_version,
                    DUE_TIME: now,
                }
            ),
        )

    def _publish(self, intent: OutboxIntent, lease: IntentStatus) -> bool:
        leased_until = epoch_ms(self._clock.now() + self._timing.claim_timeout)
        claimed = StateChanges(
            assign={
                "state": lease,
                "version": intent.next_version,
                DUE_TIME: leased_until,
                PUBLISHING: lease == IntentStatus.PUBLISHED,
            }
        )
        if not self._update(intent, claimed):
            return False
        self._queue.publish(intent.message)
        locked = replace(intent, state=lease, version=intent.next_version, due_at=leased_until)
        deadline = epoch_ms(self._clock.now() + self._timing.published_timeout)
        sent = StateChanges(
            assign={
                "state": IntentStatus.PUBLISHED,
                "version": locked.next_version,
                DUE_TIME: deadline,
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
