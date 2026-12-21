from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import cache

from invoicing.application.due_index import DUE_SHARDS, epoch_ms
from invoicing.application.reconcile_failure import report_failure
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.due_page import DuePage
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

PAGE_BUDGET = 4
MINUTE_MS = 60_000
CURSOR_FIELDS = frozenset({"position", "partition", "sort", "horizon"})
LANE_COUNT = 2
MODE_COUNT = 2
CHECKPOINT_COUNT = DUE_SHARDS * LANE_COUNT * MODE_COUNT
type CheckpointReader = Callable[[StateKey, int], StateItem | None]


def group_checkpoints(
    store: StateStore, clock: Clock, environment: FiscalEnvironment, observer: TransitionObserver
) -> CheckpointReader:
    minute = epoch_ms(clock.now()) // MINUTE_MS
    partition = f"RECONCILE#{environment}"
    bounds = StateRange(partition, "WATCH#00", f"WORK#B{DUE_SHARDS - 1:02d}")

    @cache
    def load() -> dict[StateKey, StateItem] | None:
        try:
            page = store.query_strong(bounds, limit=CHECKPOINT_COUNT + 1)
            if page.next_sort_key is not None or len(page.items) > CHECKPOINT_COUNT:
                raise ValueError("Incomplete reconciliation checkpoints")
            return {record.key: record for record in page.items}
        except InjectedFault:
            raise
        except Exception as error:
            identity = StateKey(partition, "GROUP")
            report_failure("reconcile_checkpoint_query_failure", identity, error, observer)
            return None

    def read(key: StateKey, window: int) -> StateItem | None:
        records = load() if window == minute and key.partition_key == partition else None
        if records is None:
            return store.get_strong(key)
        record = records.get(key)
        if record and record.attributes.get("leaseUntil") != 0:
            return store.get_strong(key)
        return record

    return read


@dataclass(frozen=True, slots=True)
class ReconciliationWindow:
    store: StateStore
    clock: Clock
    environment: FiscalEnvironment
    shard: int
    observer: TransitionObserver | None = None

    bulk: bool = False
    checkpoints: CheckpointReader | None = None
    _refreshed: bool = False

    @property
    def _page_budget(self) -> int:
        return PAGE_BUDGET - int(self._refreshed)

    @property
    def segment(self) -> str:
        return f"{'B' if self.bulk else ''}{self.shard:02d}"

    def run(
        self,
        visit: Callable[[tuple[StateKey, ...]], None],
        *,
        lookahead: timedelta = timedelta(),
        deadline: datetime | None = None,
    ) -> int:
        if not 0 <= self.shard < DUE_SHARDS:
            raise ValueError("Invalid shard")
        mode = "WATCH" if lookahead else "WORK"
        key = StateKey(f"RECONCILE#{self.environment}", f"{mode}#{self.segment}")
        now = self.clock.now()
        instant = epoch_ms(now)
        window = instant // MINUTE_MS
        stored = self.checkpoints(key, window) if self.checkpoints else self.store.get_strong(key)
        try:
            start = _start(stored, window, instant)
        except ValueError as error:
            report_failure("reconcile_checkpoint_invalid", key, error, self.observer)
            return self._restart(stored, visit, lookahead, deadline)
        if start is None:
            return 0
        version, cursor = start
        horizon = _horizon(stored, epoch_ms(now + lookahead))
        shard = f"DUE#{self.environment}#{self.segment}"
        page = self.store.query_due(shard, horizon, cursor)
        if (
            not page.keys
            and not page.cursor
            and not cursor
            and not (stored and "horizon" in stored.attributes)
        ):
            return 0
        lease = _lease(window, instant, version, horizon)
        expected = _owner(stored, version)
        if not self._save(StatePatch(key, lease, (expected,))):
            return self._refresh(visit, lookahead, deadline, window)
        return self._consume(visit, key, (version + 1, horizon, self._page_budget, deadline), page)

    def _refresh(
        self,
        visit: Callable[[tuple[StateKey, ...]], None],
        lookahead: timedelta,
        deadline: datetime | None,
        window: int,
    ) -> int:
        if self.checkpoints is None:
            return 0
        now = self.clock.now()
        if epoch_ms(now) // MINUTE_MS != window or (deadline is not None and now >= deadline):
            return 0
        fresh = replace(self, checkpoints=None, _refreshed=True)
        return fresh.run(visit, lookahead=lookahead, deadline=deadline)

    def _restart(
        self,
        stored: StateItem | None,
        visit: Callable[[tuple[StateKey, ...]], None],
        lookahead: timedelta,
        deadline: datetime | None,
    ) -> int:
        if stored is None:
            return 0
        instant = epoch_ms(self.clock.now())
        previous = stored.attributes.get("version")
        expected = StateCondition(item_exists=True, absent=frozenset({"version"}))
        if isinstance(previous, (dict, list)):
            raise ValueError("Non-scalar checkpoint version")
        if "version" in stored.attributes:
            expected = StateCondition(equal={"version": previous})
        version = previous + 1 if type(previous) is int and previous > 0 else instant
        horizon = epoch_ms(self.clock.now() + lookahead)
        lease = _lease(instant // MINUTE_MS, instant, version, horizon)
        reset = StateChanges(assign=lease.assign, remove=CURSOR_FIELDS - {"horizon"})
        if not self._save(StatePatch(stored.key, reset, (expected,))):
            return 0
        page = self.store.query_due(f"DUE#{self.environment}#{self.segment}", horizon, None)
        return self._consume(
            visit, stored.key, (version + 1, horizon, self._page_budget, deadline), page
        )

    def _recent(self, shard: str, instant: int) -> tuple[StateKey, ...]:
        return self.store.query_due(shard, instant, None, newest_since=instant - 2 * MINUTE_MS).keys

    def _consume(
        self,
        visit: Callable[[tuple[StateKey, ...]], None],
        key: StateKey,
        position: tuple[int, int, int, datetime | None],
        page: DuePage,
    ) -> int:
        version, horizon, remaining, deadline = position
        visit(page.keys)
        cursor = page.cursor
        stop = remaining == 1 or (deadline is not None and self.clock.now() >= deadline)
        changes = _checkpoint(cursor, version + 1, stop)
        expected = StateCondition(equal={"version": version})
        if not self._save(StatePatch(key, changes, (expected,))):
            return 0
        if not cursor or stop:
            return 1
        shard = f"DUE#{self.environment}#{self.segment}"
        consumed = 1
        if remaining == self._page_budget and key.sort_key.startswith("WORK#B"):
            instant = epoch_ms(self.clock.now())
            if cursor.due_at <= instant - MINUTE_MS:
                recent = self._recent(shard, instant)
                visit(tuple(record for record in recent if record not in page.keys))
                visit = _excluding(visit, frozenset(recent))
                consumed += 1
        if deadline is not None and self.clock.now() >= deadline:
            release = _checkpoint(cursor, version + 2, True)
            owner = StateCondition(equal={"version": version + 1})
            self._save(StatePatch(key, release, (owner,)))
            return consumed
        following = self.store.query_due(shard, horizon, cursor)
        return consumed + self._consume(
            visit, key, (version + 1, horizon, remaining - consumed, deadline), following
        )

    def _save(self, patch: StatePatch) -> bool:
        try:
            self.store.transact((patch,))
        except (PreconditionFailed, WriteConflict):
            return False
        return True


def _excluding(
    visit: Callable[[tuple[StateKey, ...]], None], seen: frozenset[StateKey]
) -> Callable[[tuple[StateKey, ...]], None]:
    return lambda keys: visit(tuple(key for key in keys if key not in seen))


def _start(
    stored: StateItem | None, window: int, instant: int
) -> tuple[int, DueCursor | None] | None:
    if stored is None:
        return 0, None
    match stored.attributes:
        case {"version": int(version), "window": int(previous), "leaseUntil": int(until)}:
            if any(type(value) is not int or value < 0 for value in (version, previous, until)):
                raise ValueError("Invalid checkpoint owner")
            if previous >= window or until > instant:
                return None
        case _:
            raise ValueError("Invalid reconciliation ownership")
    if "horizon" in stored.attributes and type(stored.attributes["horizon"]) is not int:
        raise ValueError("Invalid checkpoint horizon")
    match stored.attributes:
        case {
            "position": int(due),
            "partition": str(partition),
            "sort": str(sort),
            "horizon": int(),
        }:
            if not partition or not sort or type(due) is not int:
                raise ValueError("Invalid checkpoint cursor")
            return version, DueCursor(due, StateKey(partition, sort))
        case _:
            if (CURSOR_FIELDS - {"horizon"}).intersection(stored.attributes):
                raise ValueError("Incomplete reconciliation cursor")
            return version, None


def _horizon(stored: StateItem | None, fallback: int) -> int:
    horizon = stored.attributes.get("horizon") if stored else None
    return horizon if type(horizon) is int else fallback


def _checkpoint(cursor: DueCursor | None, version: int, last: bool) -> StateChanges:
    if cursor is None:
        return StateChanges(assign={"version": version, "leaseUntil": 0}, remove=CURSOR_FIELDS)
    return StateChanges(
        assign={
            "version": version,
            "position": cursor.due_at,
            "partition": cursor.key.partition_key,
            "sort": cursor.key.sort_key,
            **({"leaseUntil": 0} if last else {}),
        }
    )


def _lease(window: int, instant: int, version: int, horizon: int) -> StateChanges:
    return StateChanges(
        assign={
            "window": window,
            "leaseUntil": instant + MINUTE_MS,
            "version": version + 1,
            "horizon": horizon,
        }
    )


def _owner(stored: StateItem | None, version: int) -> StateCondition:
    if stored is None:
        return StateCondition(item_exists=False)
    return StateCondition(equal={"version": version})
