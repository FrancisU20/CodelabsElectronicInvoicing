from datetime import datetime, timedelta
from hashlib import sha256

from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.dispatch_settings import (
    R1_DELAY,
    RATE_TTL_SECONDS,
    RECEIVE_OPERATION,
    SEND_LEASE,
    DispatchSettings,
)
from invoicing.application.dispatch.slot_lease import SlotLease
from invoicing.application.due_index import epoch_ms
from invoicing.domain.dispatch.attempt_phase import AttemptPhase
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.write_conflict import WriteConflict

MILLIS_PER_SECOND = 1000
HOLDER = "holder"
LEASE = "leaseUntil"
CALLS = "calls"
BULK_CALLS = "bulkCalls"
OPEN_UNTIL = "openUntil"
INTERACTIVE_SATURATION = "SoapLimiterSaturated"
BULK_SATURATION = "BulkSoapLimiterSaturated"


class SoapLimiter:
    def __init__(
        self,
        store: StateStore,
        clock: Clock,
        settings: DispatchSettings,
        observer: TransitionObserver,
        *,
        authorization_settings: DispatchSettings | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._settings = settings
        self._observer = observer
        self._authorization_settings = authorization_settings or settings

    def acquire(
        self, permit: DispatchPermit, *, held: StateCheck | None = None
    ) -> SlotLease | None:
        now = epoch_ms(self._clock.now())
        lease = self._select_slots(permit, now)
        rate = self._rate(permit, now // MILLIS_PER_SECOND)
        if lease is None or rate is None:
            self._observer.increment(
                INTERACTIVE_SATURATION
                if permit.lane == DispatchLane.INTERACTIVE
                else BULK_SATURATION
            )
            return None
        operations = (
            _take_slot(
                _slot(permit.environment_partition, lease.environment_slot), permit, lease, now
            ),
            _take_slot(_slot(permit.issuer_partition, lease.issuer_slot), permit, lease, now),
            *rate,
            StateCheck(self._breaker(permit), _free(OPEN_UNTIL, now + 1)),
            *self._receipt_guards(permit, lease, held),
        )
        if self._transact(operations):
            return lease
        return None

    def _receipt_guards(
        self, permit: DispatchPermit, lease: SlotLease, held: StateCheck | None
    ) -> tuple[StateOperation, ...]:
        if permit.operation == AUTHORIZE_OPERATION:
            return ()
        sending = AttemptPhase.apply(
            Transition(AttemptPhase.WAITING_SLOT, AttemptPhase.SENDING), self._observer
        )
        return (
            StateCheck(
                permit.header,
                (
                    StateCondition(
                        equal={
                            "currentAttemptId": permit.attempt_id,
                            "fiscalStatus": FiscalStatus.SUBMITTING,
                        }
                    ),
                ),
            ),
            *((held,) if held is not None else ()),
            StatePatch(
                permit.attempt,
                StateChanges(
                    assign={
                        "phase": sending,
                        "sendLeaseUntil": lease.until,
                        "environmentSlot": lease.environment_slot,
                        "issuerSlot": lease.issuer_slot,
                    },
                ),
                (StateCondition(equal={"phase": AttemptPhase.WAITING_SLOT}),),
            ),
        )

    def _limits(self, permit: DispatchPermit) -> DispatchSettings:
        match permit.operation:
            case operation if operation == RECEIVE_OPERATION:
                return self._settings
            case operation if operation == AUTHORIZE_OPERATION:
                return self._authorization_settings
            case _:
                raise ValueError("Unsupported SOAP limiter operation")

    def release(self, permit: DispatchPermit, lease: SlotLease) -> None:
        condition = StateCondition(equal={HOLDER: permit.attempt_id})
        remove = StateChanges(remove=frozenset({HOLDER, LEASE}))
        self._transact(
            (
                StatePatch(
                    _slot(permit.environment_partition, lease.environment_slot),
                    remove,
                    (condition,),
                ),
            )
        )
        self._transact(
            (StatePatch(_slot(permit.issuer_partition, lease.issuer_slot), remove, (condition,)),)
        )

    def prepare_suspension(
        self, permit: DispatchPermit, recorded: datetime
    ) -> tuple[StateOperation, ...]:
        until = epoch_ms(recorded + R1_DELAY)
        if until <= epoch_ms(self._clock.now()):
            return ()
        key = self._breaker(permit)
        current = self._store.get_strong(key)
        existing = current.attributes.get(OPEN_UNTIL) if current is not None else None
        if type(existing) is int and existing >= until:
            return ()
        return (
            StatePatch(key, StateChanges(assign={OPEN_UNTIL: until}), _free(OPEN_UNTIL, until)),
        )

    @staticmethod
    def _breaker(permit: DispatchPermit) -> StateKey:
        return StateKey(permit.environment_partition, "BREAKER")

    def _select_slots(self, permit: DispatchPermit, now: int) -> SlotLease | None:
        settings = self._limits(permit)
        available = settings.environment_slots
        issuer_capacity = settings.issuer_slots
        if permit.lane == DispatchLane.BULK:
            available -= settings.reserved_slots
            issuer_capacity = max(1, issuer_capacity - settings.reserved_slots)
        environment_slot = self._available(permit.environment_partition, available, now)
        issuer_slot = self._available(permit.issuer_partition, issuer_capacity, now)
        if environment_slot is None or issuer_slot is None:
            return None
        return SlotLease(
            environment_slot, issuer_slot, now + SEND_LEASE // timedelta(milliseconds=1)
        )

    def _available(self, partition: str, limit: int, now: int) -> int | None:
        return next(
            (index for index in range(limit) if self._slot_is_free(_slot(partition, index), now)),
            None,
        )

    def _slot_is_free(self, key: StateKey, now: int) -> bool:
        item = self._store.get_strong(key)
        if item is None or HOLDER not in item.attributes:
            return True
        until = item.attributes.get(LEASE)
        return type(until) is int and until < now

    def _rate(self, permit: DispatchPermit, second: int) -> tuple[StatePatch, StatePatch] | None:
        settings = self._limits(permit)
        shard = int.from_bytes(sha256(permit.attempt_id.encode()).digest(), "big") % settings.shards
        environment_cap = _shard_cap(settings.environment_rate, shard, settings.shards)
        caps = {CALLS: environment_cap}
        if permit.lane == DispatchLane.BULK:
            budget = settings.environment_rate - settings.reserved_rate
            quota_shard = (shard - second) % settings.shards if budget < settings.shards else shard
            bulk_cap = _shard_cap(budget, quota_shard, settings.shards)
            if bulk_cap == 0:
                return None
            caps[BULK_CALLS] = bulk_cap
        return (
            _count(StateKey(permit.environment_partition, f"SHARD#{shard}#{second}"), second, caps),
            _count(
                StateKey(permit.issuer_partition, f"WINDOW#{second}"),
                second,
                {CALLS: settings.issuer_rate},
            ),
        )

    def _transact(self, operations: tuple[StateOperation, ...]) -> bool:
        try:
            self._store.transact(operations)
        except (PreconditionFailed, WriteConflict):
            return False
        return True


def _slot(partition: str, index: int) -> StateKey:
    return StateKey(partition, f"SLOT#{index}")


def _shard_cap(limit: int, shard: int, shards: int) -> int:
    base, remainder = divmod(limit, shards)
    return base + int(shard < remainder)


def _free(attribute: str, now: int, holder: str | None = None) -> tuple[StateCondition, ...]:
    return (
        StateCondition(absent=frozenset({holder or attribute})),
        StateCondition(less_than={attribute: now}),
    )


def _take_slot(key: StateKey, permit: DispatchPermit, lease: SlotLease, now: int) -> StatePatch:
    return StatePatch(
        key,
        StateChanges(assign={HOLDER: permit.attempt_id, LEASE: lease.until}),
        _free(LEASE, now, HOLDER),
    )


def _count(key: StateKey, second: int, caps: dict[str, int]) -> StatePatch:
    conditions = tuple(
        StateCondition(
            absent=frozenset(name for name in caps if name not in existing),
            less_than={name: caps[name] for name in existing},
        )
        for existing in ((), (CALLS,), (BULK_CALLS,), (CALLS, BULK_CALLS))
        if all(name in caps for name in existing)
    )
    return StatePatch(
        key,
        StateChanges(
            assign={"expiresAt": second + RATE_TTL_SECONDS}, increment=dict.fromkeys(caps, 1)
        ),
        conditions,
    )
