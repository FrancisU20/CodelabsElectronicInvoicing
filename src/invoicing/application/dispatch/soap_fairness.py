from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256

from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.state.state_value import StateValue

SECOND_MS = 1000
WAIT_MS = 6 * SECOND_MS
BULK_WINDOW = "lastBulkWindow"
MAX_WAITERS = 256
FAIRNESS = "FAIRNESS"
VERSION = "version"
type Waiting = tuple[tuple[str, int], ...]


def _waiting(value: StateValue, now: int) -> Waiting:
    if not isinstance(value, list) or len(value) > MAX_WAITERS:
        raise ValueError("Invalid SOAP demand")

    def entry(record: StateValue) -> tuple[str, int]:
        match record:
            case [str(issuer), int(until)] if type(until) is int:
                return issuer, until
        raise ValueError("Invalid SOAP waiter")

    return tuple(pair for pair in map(entry, value) if pair[1] > now)


@dataclass(frozen=True, slots=True)
class SoapFairness:
    key: StateKey
    version: int
    issuer: str
    lane: DispatchLane
    now: int
    order: Waiting
    bulk: Waiting
    bulk_used: bool

    @classmethod
    def read(cls, store: StateStore, permit: DispatchPermit, now: int) -> SoapFairness:
        key = StateKey(permit.environment_partition, FAIRNESS)
        stored = store.get_strong(key)
        fields = stored.attributes if stored else {}
        version = fields.get(VERSION) if stored else 0
        if type(version) is not int or version < int(stored is not None):
            raise ValueError("Invalid SOAP priority version")
        issuer = sha256(permit.document.target.issuer_id.encode()).hexdigest()
        order = _waiting(fields.get(permit.lane, []), now)
        bulk = (
            order
            if permit.lane == DispatchLane.BULK
            else _waiting(fields.get(DispatchLane.BULK, []), now)
        )
        used = fields.get(BULK_WINDOW) == now // SECOND_MS
        return cls(key, version, issuer, permit.lane, now, order, bulk, used)

    @property
    def eligible(self) -> bool:
        if self.lane == DispatchLane.BULK and self.bulk_used:
            return False
        return not self.order or self.order[0][0] == self.issuer

    def retry_at(self) -> int | None:
        if self.lane != DispatchLane.BULK:
            return None
        position = next(
            (rank for rank, (issuer, expiry) in enumerate(self.order) if issuer == self.issuer),
            None,
        )
        if position is None:
            return None
        delay = max(1, position + int(self.bulk_used)) * SECOND_MS
        return self.now + min(delay, WAIT_MS // 2)

    @property
    def reserve_bulk(self) -> bool:
        return self.lane == DispatchLane.INTERACTIVE and bool(self.bulk)

    @property
    def reserve_issuer(self) -> bool:
        return self.reserve_bulk and any(issuer == self.issuer for issuer, expiry in self.bulk)

    def expected(self) -> StateCondition:
        return (
            StateCondition(equal={VERSION: self.version})
            if self.version
            else StateCondition(item_exists=False)
        )

    def grant(self) -> StatePatch | StateCheck:
        if self.lane == DispatchLane.INTERACTIVE and not self.order:
            return StateCheck(self.key, (self.expected(),))
        grant = self.change(waiting=False, granted=True)
        if grant is None:
            raise ValueError("Missing SOAP turn")
        return grant

    def change(self, *, waiting: bool, granted: bool = False) -> StatePatch | None:
        queue = dict(self.order)
        if waiting:
            if self.issuer not in queue and len(queue) >= MAX_WAITERS:
                return None
            if queue.get(self.issuer, 0) > self.now + WAIT_MS // 2:
                return None
            queue[self.issuer] = self.now + WAIT_MS
        else:
            queue.pop(self.issuer, None)
        entries: list[StateValue] = [[issuer, expiry] for issuer, expiry in queue.items()]
        expected = self.expected()
        fields: dict[str, StateValue] = {self.lane: entries, VERSION: self.version + 1}
        if granted and self.lane == DispatchLane.BULK:
            fields[BULK_WINDOW] = self.now // SECOND_MS
        changes = StateChanges(assign=fields)
        return StatePatch(self.key, changes, (expected,))
