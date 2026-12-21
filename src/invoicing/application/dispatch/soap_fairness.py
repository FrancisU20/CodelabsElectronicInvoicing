from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from secrets import randbelow

from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.dispatch_settings import DispatchSettings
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
CHECKOUT_WINDOWS = 2
CHECKOUT_JITTER_BUCKETS = 16
BULK_WINDOW = "lastBulkWindow"
MAX_WAITERS = 256
FINGERPRINT_LENGTH = sha256().digest_size * 2
FAIRNESS = "FAIRNESS"
VERSION = "version"
type PollRank = tuple[int, str]
type Waiting = tuple[tuple[str, int], ...]


def checkout_retry_at(
    now: int, *, prefer_next: bool = True, jitter_buckets: int = CHECKOUT_JITTER_BUCKETS
) -> int:
    if randbelow(jitter_buckets) == 0:
        prefer_next = not prefer_next
    return now + (SECOND_MS if prefer_next else CHECKOUT_WINDOWS * SECOND_MS)


def _waiting(value: StateValue, now: int) -> Waiting:
    if not isinstance(value, list) or len(value) > MAX_WAITERS:
        raise ValueError("Invalid SOAP demand")

    def entry(record: StateValue) -> tuple[str, int]:
        match record:
            case [str(issuer), int(until)] if type(until) is int:
                return issuer, until
        raise ValueError("Invalid SOAP waiter")

    return tuple(pair for pair in map(entry, value) if pair[1] > now)


def _rank(permit: DispatchPermit) -> PollRank | None:
    if permit.operation != AUTHORIZE_OPERATION or permit.poll_due is None:
        return None
    document = permit.document
    identity = f"{document.identifier}#{document.revision}"
    return permit.poll_due, sha256(identity.encode()).hexdigest()


def _rank_field(lane: DispatchLane) -> str:
    return f"poll-{lane}"


def _ranks(value: StateValue, order: Waiting) -> dict[str, PollRank]:
    if not isinstance(value, dict) or len(value) > MAX_WAITERS:
        raise ValueError("Invalid authorization priorities")

    def rank(record: StateValue, expiry: int) -> PollRank | None:
        match record:
            case [int(until), int(due), str(identity)] if (
                type(due) is int and type(until) is int and len(identity) == FINGERPRINT_LENGTH
            ):
                return (due, identity) if until == expiry else None
        raise ValueError("Invalid authorization priority")

    return {
        issuer: priority
        for issuer, expiry in order
        if issuer in value and (priority := rank(value[issuer], expiry)) is not None
    }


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
    candidate: PollRank | None
    ranks: dict[str, PollRank]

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
        ranks = _ranks(fields.get(_rank_field(permit.lane), {}), order)
        return cls(key, version, issuer, permit.lane, now, order, bulk, used, _rank(permit), ranks)

    @property
    def earlier_poll_waiting(self) -> bool:
        owner = self.ranks.get(self.issuer)
        if owner is None or self.candidate is None:
            return False
        due, identity = self.candidate
        return owner[1] != identity and owner[0] <= due

    @property
    def eligible(self) -> bool:
        if self.lane == DispatchLane.BULK and self.bulk_used:
            return False
        return (not self.order or self.order[0][0] == self.issuer) and not self.earlier_poll_waiting

    def retry_at(self, settings: DispatchSettings) -> int | None:
        position = next(
            (rank for rank, (issuer, expiry) in enumerate(self.order) if issuer == self.issuer),
            None,
        )
        if position is None:
            return None
        if self.lane == DispatchLane.INTERACTIVE:
            rate = settings.reserved_rate if self.reserve_bulk else settings.environment_rate
            return checkout_retry_at(self.now, prefer_next=position < CHECKOUT_WINDOWS * rate)
        if self.earlier_poll_waiting:
            return self.now + WAIT_MS // 2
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
            if not self._should_wait(queue):
                return None
            queue[self.issuer] = self.now + WAIT_MS
        else:
            queue.pop(self.issuer, None)
        entries: list[StateValue] = [[issuer, expiry] for issuer, expiry in queue.items()]
        expected = self.expected()
        fields: dict[str, StateValue] = {self.lane: entries, VERSION: self.version + 1}
        if self.ranks or (waiting and self.candidate is not None):
            fields[_rank_field(self.lane)] = self._priorities(queue)
        if granted and self.lane == DispatchLane.BULK:
            fields[BULK_WINDOW] = self.now // SECOND_MS
        changes = StateChanges(assign=fields)
        return StatePatch(self.key, changes, (expected,))

    def _should_wait(self, queue: dict[str, int]) -> bool:
        if self.issuer not in queue:
            return len(queue) < MAX_WAITERS
        if self.earlier_poll_waiting:
            return False
        if self.candidate is not None and self.ranks.get(self.issuer) != self.candidate:
            return True
        return queue[self.issuer] <= self.now + WAIT_MS // 2

    def _priorities(self, queue: dict[str, int]) -> dict[str, StateValue]:
        ranks = dict(self.ranks)
        if self.issuer in queue and self.candidate is not None:
            ranks[self.issuer] = self.candidate
        else:
            ranks.pop(self.issuer, None)
        return {issuer: [queue[issuer], due, identity] for issuer, (due, identity) in ranks.items()}
