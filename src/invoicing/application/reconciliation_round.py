from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from invoicing.application.due_index import DUE_SHARDS, epoch_ms
from invoicing.application.reconcile_failure import report_failure
from invoicing.application.reconciliation_window import MINUTE_MS
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_key import StateKey

type Visit = Callable[[int, bool, datetime], int]

WATCH_RESERVE = timedelta(seconds=10)
POSITION_DEFERRED = "ReconcilePositionDeferred"


@dataclass(frozen=True, slots=True)
class ReconciliationRound:
    fanout: int
    clock: Clock
    environment: FiscalEnvironment
    observer: TransitionObserver

    def __post_init__(self) -> None:
        if type(self.fanout) is not int or not 1 <= self.fanout <= 2 * DUE_SHARDS:
            raise ValueError("Invalid reconciliation fan-out")

    def run(
        self, group: int, deadline: datetime, execute: Visit, *, bulk: Visit | None = None
    ) -> tuple[int, int, int, int]:
        if type(group) is not int or not 0 <= group < self.fanout:
            raise ValueError("Invalid reconciliation group")
        minute = epoch_ms(self.clock.now()) // MINUTE_MS
        work_deadline = deadline - WATCH_RESERVE

        def intervals(monitor: bool) -> tuple[tuple[Visit, datetime], ...]:
            end = deadline if monitor else work_deadline
            if bulk is None:
                return ((execute, end),)
            start = work_deadline if monitor else self.clock.now()
            return (execute, start + (end - start) / 2), (bulk, end)

        positions = tuple(
            (shard, mode, limit, visitor, index == 1)
            for monitor in (False, True)
            for index, (visitor, limit) in enumerate(intervals(monitor))
            for shard, mode in self._positions(group, minute, monitor)
        )
        outcomes = tuple(
            self._visit(shard, monitor, limit, visitor, isolated)
            for shard, monitor, limit, visitor, isolated in positions
            if self.clock.now() < limit
        )
        visited = len(outcomes)
        return visited, len(positions) - visited, outcomes.count(None), sum(filter(None, outcomes))

    def _positions(self, group: int, minute: int, monitor: bool) -> tuple[tuple[int, bool], ...]:
        offset = DUE_SHARDS if monitor else 0
        selected = tuple(
            (index - offset, monitor)
            for index in range(offset, offset + DUE_SHARDS)
            if index % self.fanout == group
        )
        if not selected:
            return ()
        start = minute % len(selected)
        return selected[start:] + selected[:start]

    def _visit(
        self,
        shard: int,
        monitor: bool,
        deadline: datetime,
        execute: Visit,
        bulk: bool,
    ) -> int | None:
        try:
            return execute(shard, monitor, deadline)
        except InjectedFault:
            raise
        except Exception as error:
            mode = "WATCH" if monitor else "WORK"
            key = StateKey(
                f"RECONCILE#{self.environment}", f"{mode}#{'B' if bulk else ''}{shard:02d}"
            )
            report_failure("reconcile_position_failure", key, error, self.observer)
            return None
