from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256

from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.dispatch_settings import (
    RATE_TTL_SECONDS,
    RECEIVE_OPERATION,
    SEND_LEASE,
    DispatchSettings,
)
from invoicing.application.dispatch.slot_lease import SlotLease
from invoicing.application.dispatch.soap_circuit import INITIAL_MS, SoapCircuit
from invoicing.application.dispatch.soap_fairness import SoapFairness, checkout_retry_at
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
CHECKOUT_POLL_JITTER_BUCKETS = 64
HOLDER = "holder"
LEASE = "leaseUntil"
CALLS = "calls"
BULK_CALLS = "bulkCalls"
INTERACTIVE_CALLS = "interactiveCalls"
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
        return self._acquire(permit, held, recheck=True)

    def _acquire(
        self, permit: DispatchPermit, held: StateCheck | None, *, recheck: bool
    ) -> SlotLease | None:
        now = epoch_ms(self._clock.now())
        circuit = SoapCircuit.read(self._store, permit)
        if circuit.until > now:
            return None
        fairness = SoapFairness.read(self._store, permit, now) if self._store.isolate_bulk else None
        if fairness and not fairness.eligible:
            self._defer(permit, fairness, held)
            return None
        lease, issuer_busy = self._select_slots(permit, now, fairness)
        rate = self._rate(permit, now // MILLIS_PER_SECOND, fairness)
        if lease is None or rate is None:
            self._defer(permit, fairness, held, issuer_busy=issuer_busy)
            return None
        lease = replace(
            lease,
            circuit_version=circuit.version + int(bool(circuit.until)),
            probe=bool(circuit.until),
        )
        grant = fairness.grant() if fairness else None
        operations = (
            _take_slot(
                _slot(permit.environment_partition, lease.environment_slot), permit, lease, now
            ),
            _take_slot(_slot(permit.issuer_partition, lease.issuer_slot), permit, lease, now),
            *rate,
            circuit.reserve(permit, lease),
            *((grant,) if grant else ()),
            *self._receipt_guards(permit, lease, held),
        )
        if self._transact(operations):
            return lease
        if fairness:
            current = SoapFairness.read(self._store, permit, now)
            if recheck and current.version != fairness.version:
                return self._acquire(permit, held, recheck=False)
            self._defer(permit, current, held)
        return None

    def _defer(
        self,
        permit: DispatchPermit,
        fairness: SoapFairness | None,
        held: StateCheck | None,
        *,
        issuer_busy: bool = False,
    ) -> None:
        self._observer.increment(
            INTERACTIVE_SATURATION if permit.lane == DispatchLane.INTERACTIVE else BULK_SATURATION
        )
        if fairness is None:
            return
        waiting = not (issuer_busy and fairness.order and fairness.eligible)
        change = fairness.change(waiting=waiting)
        if not change:
            return
        guards = self._receipt_guards(permit, None, held)
        if self._transact((*guards, change)) or not waiting or fairness.candidate is None:
            return
        current = SoapFairness.read(self._store, permit, epoch_ms(self._clock.now()))
        priority = current.change(waiting=True)
        if priority:
            self._transact((priority,))

    def _receipt_guards(
        self, permit: DispatchPermit, lease: SlotLease | None, held: StateCheck | None
    ) -> tuple[StateOperation, ...]:
        if permit.operation == AUTHORIZE_OPERATION:
            return ()
        guards = (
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
        )
        waiting = (StateCondition(equal={"phase": AttemptPhase.WAITING_SLOT}),)
        if lease is None:
            return *guards, StateCheck(permit.attempt, waiting)
        sending = AttemptPhase.apply(
            Transition(AttemptPhase.WAITING_SLOT, AttemptPhase.SENDING), self._observer
        )
        return (
            *guards,
            StatePatch(
                permit.attempt,
                StateChanges(
                    assign={
                        "phase": sending,
                        "sendLeaseUntil": lease.until,
                        "environmentSlot": lease.environment_slot,
                        "issuerSlot": lease.issuer_slot,
                        "circuitVersion": lease.circuit_version,
                        "circuitProbe": lease.probe,
                    },
                ),
                waiting,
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

    def retry_at(self, permit: DispatchPermit) -> int | None:
        return self.circuit_retry_at(permit) or self.quota_retry_at(permit)

    def circuit_retry_at(self, permit: DispatchPermit) -> int | None:
        return SoapCircuit.read(self._store, permit).retry_at(epoch_ms(self._clock.now()))

    def quota_retry_at(self, permit: DispatchPermit) -> int | None:
        if not self._store.isolate_bulk:
            return None
        now = epoch_ms(self._clock.now())
        if permit.lane == DispatchLane.INTERACTIVE and permit.operation == AUTHORIZE_OPERATION:
            if permit.poll_due is None:
                return None
            return checkout_retry_at(now, jitter_buckets=CHECKOUT_POLL_JITTER_BUCKETS)
        return SoapFairness.read(self._store, permit, now).retry_at(self._limits(permit))

    def prepare_result(
        self, permit: DispatchPermit, lease: SlotLease, recorded: datetime, *, healthy: bool | None
    ) -> tuple[StateOperation, ...]:
        if not lease.probe and healthy is not False:
            return ()
        now = epoch_ms(self._clock.now())
        if now >= lease.until or (not lease.probe and now >= epoch_ms(recorded) + INITIAL_MS):
            return ()
        circuit = SoapCircuit.read(self._store, permit)
        return circuit.complete(permit, lease, epoch_ms(recorded), healthy)

    def _select_slots(
        self, permit: DispatchPermit, now: int, fairness: SoapFairness | None
    ) -> tuple[SlotLease | None, bool]:
        settings = self._limits(permit)
        available = settings.environment_slots
        issuer_capacity = settings.issuer_slots
        if permit.lane == DispatchLane.BULK:
            available -= settings.reserved_slots
            issuer_capacity = max(1, issuer_capacity - settings.reserved_slots)
        environment_slots = range(available)
        issuer_slots = range(issuer_capacity)
        if fairness and permit.lane == DispatchLane.INTERACTIVE:
            environment_slots = range(available - 1, int(fairness.reserve_bulk) - 1, -1)
            issuer_slots = range(issuer_capacity - 1, int(fairness.reserve_issuer) - 1, -1)
        environment_slot = self._available(permit.environment_partition, environment_slots, now)
        if environment_slot is None:
            return None, False
        issuer_slot = self._available(permit.issuer_partition, issuer_slots, now)
        if issuer_slot is None:
            return None, True
        return SlotLease(
            environment_slot, issuer_slot, now + SEND_LEASE // timedelta(milliseconds=1)
        ), False

    def _available(self, partition: str, indices: range, now: int) -> int | None:
        return next(
            (index for index in indices if self._slot_is_free(_slot(partition, index), now)),
            None,
        )

    def _slot_is_free(self, key: StateKey, now: int) -> bool:
        item = self._store.get_strong(key)
        if item is None or HOLDER not in item.attributes:
            return True
        until = item.attributes.get(LEASE)
        return type(until) is int and until < now

    def _rate(
        self, permit: DispatchPermit, second: int, fairness: SoapFairness | None
    ) -> tuple[StatePatch, StatePatch] | None:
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
        elif fairness:
            caps[INTERACTIVE_CALLS] = (
                settings.reserved_rate if fairness.reserve_bulk else environment_cap
            )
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
    additional = next((name for name in caps if name != CALLS), BULK_CALLS)
    conditions = tuple(
        StateCondition(
            absent=frozenset(name for name in caps if name not in existing),
            less_than={name: caps[name] for name in existing},
        )
        for existing in ((), (CALLS,), (additional,), (CALLS, additional))
        if all(name in caps for name in existing)
    )
    return StatePatch(
        key,
        StateChanges(
            assign={"expiresAt": second + RATE_TTL_SECONDS}, increment=dict.fromkeys(caps, 1)
        ),
        conditions,
    )
