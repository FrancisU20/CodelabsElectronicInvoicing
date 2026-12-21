from __future__ import annotations

from dataclasses import dataclass
from secrets import randbelow

from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.slot_lease import SlotLease
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation, StateStore

OPEN = "openUntil"
OWNER = "probeOwner"
VERSION = "circuitVersion"
BACKOFF = "backoffMs"
RECOVERING = "recovering"
INITIAL_MS = 30_000
MAXIMUM_MS = 300_000
RECOVERY_MS = 1_000
PROBE_RECHECK_MS = 5_000


@dataclass(frozen=True, slots=True)
class SoapCircuit:
    key: StateKey
    version: int
    until: int
    delay: int
    owner: str | None
    recovering: bool

    @classmethod
    def read(cls, store: StateStore, permit: DispatchPermit) -> SoapCircuit:
        key = StateKey(permit.environment_partition, "BREAKER")
        record = store.get_strong(key)
        fields = record.attributes if record else {}
        version = fields.get(VERSION, 0)
        until = fields.get(OPEN, 0)
        delay = fields.get(BACKOFF, INITIAL_MS)
        owner = fields.get(OWNER)
        if type(version) is not int or type(until) is not int or type(delay) is not int:
            raise ValueError("Invalid SOAP circuit")
        if owner is not None and not isinstance(owner, str):
            raise ValueError("Invalid SOAP probe owner")
        return cls(key, version, until, delay, owner, fields.get(RECOVERING) is True)

    def retry_at(self, now: int) -> int | None:
        if self.until <= now:
            return None
        wait = self.until - now
        if self.owner:
            wait = min(wait, PROBE_RECHECK_MS)
        delay = max(RECOVERY_MS, wait)
        return now + delay + randbelow(min(PROBE_RECHECK_MS, delay))

    def _condition(self) -> StateCondition:
        return StateCondition(
            equal={
                **({VERSION: self.version} if self.version else {}),
                **({OPEN: self.until} if self.until else {}),
                **({OWNER: self.owner} if self.owner else {}),
            },
            absent=frozenset(
                name
                for name, value in (
                    (VERSION, self.version),
                    (OPEN, self.until),
                    (OWNER, self.owner),
                )
                if not value
            ),
        )

    def reserve(self, permit: DispatchPermit, lease: SlotLease) -> StateOperation:
        if not self.until:
            return StateCheck(self.key, (self._condition(),))
        claim = StateChanges(
            assign={
                OPEN: lease.until,
                OWNER: permit.attempt_id,
                VERSION: lease.circuit_version,
                RECOVERING: self.recovering and self.owner is None,
            }
        )
        return StatePatch(self.key, claim, (self._condition(),))

    def complete(
        self, permit: DispatchPermit, lease: SlotLease, recorded: int, healthy: bool | None
    ) -> tuple[StateOperation, ...]:
        if lease.circuit_version != self.version:
            return ()
        if lease.probe:
            if self.owner != permit.attempt_id or self.until != lease.until:
                return ()
        elif self.until or healthy is not False:
            return ()
        return (StatePatch(self.key, self._transition(recorded, healthy), (self._condition(),)),)

    def _transition(self, recorded: int, healthy: bool | None) -> StateChanges:
        advance = {VERSION: 1}
        if healthy is False:
            delay = min(MAXIMUM_MS, self.delay * 2) if self.until else INITIAL_MS
            return StateChanges(
                assign={OPEN: recorded + delay, BACKOFF: delay},
                remove=frozenset({OWNER, RECOVERING}),
                increment=advance,
            )
        if healthy and self.recovering:
            return StateChanges(
                remove=frozenset({OWNER, OPEN, BACKOFF, RECOVERING}), increment=advance
            )
        return StateChanges(
            assign={OPEN: recorded + RECOVERY_MS, RECOVERING: healthy is True},
            remove=frozenset({OWNER}),
            increment=advance,
        )
