from datetime import UTC, datetime, timedelta
from hashlib import sha256
from unittest.mock import Mock, patch

import pytest

from invoicing.application import reconciliation_round
from invoicing.application.admission.admission_state import ADMISSION_TIMEOUT
from invoicing.application.due_index import DUE_SHARDS, epoch_ms
from invoicing.application.reconciliation_round import ReconciliationRound
from invoicing.application.reconciliation_window import ReconciliationWindow
from invoicing.composition import reconcile
from invoicing.composition.dev_celcer import DEV_CELCER
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.bulk_recovery_groups import GROUP_COUNT, BulkRecoveryGroups
from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.due_page import DuePage
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_page import StatePage
from invoicing.ports.state.state_put import StatePut
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

pytestmark = pytest.mark.arch("§7.1 §8 §10.4")
START = datetime(2026, 1, 1, tzinfo=UTC)
ENVIRONMENT = FiscalEnvironment.CERTIFICATION
BUDGET = timedelta(seconds=40)


@pytest.mark.parametrize("fanout", [1, 4, 32])
def test_round_groups_cover_every_position_exactly_once(fanout: int) -> None:
    worker = ReconciliationRound(
        fanout, MemoryClock(START), ENVIRONMENT, RecordingTransitionObserver()
    )
    positions: list[tuple[int, bool]] = []

    def visit(shard: int, monitor: bool, deadline: datetime) -> int:
        positions.append((shard, monitor))
        return 0

    def verify(group: int) -> None:
        offset = len(positions)
        worker.run(group, START + BUDGET, visit)
        modes = [monitor for shard, monitor in positions[offset:]]
        assert modes == sorted(modes)
        assert all(
            (shard + DUE_SHARDS * monitor) % fanout == group
            for shard, monitor in positions[offset:]
        )

    tuple(map(verify, range(fanout)))
    assert len(positions) == len(set(positions)) == 32


@pytest.mark.parametrize("reserve_reached", [False, True])
def test_round_defers_positions_after_the_deadline(reserve_reached: bool) -> None:
    runtime = Mock(environment=ENVIRONMENT, settings={"RECONCILE_FANOUT": "4"})
    runtime.clock = MemoryClock(START)

    def visit(*args: object, **kwargs: object) -> int:
        if reserve_reached and execute.call_count == 2:
            runtime.clock.advance(timedelta(seconds=30))
        if execute.call_count == 3:
            runtime.clock.advance(START + BUDGET - runtime.clock.now())
        return 1

    with (
        patch.object(reconcile, "_runtime", return_value=(runtime, Mock())),
        patch.object(ReconciliationWindow, "run", side_effect=visit) as execute,
        patch.object(reconcile, "LOGGER") as logger,
    ):
        reconcile.handler({"group": 0}, None)
    assert execute.call_count == 3
    work_limit = START + timedelta(seconds=30)
    assert [invocation.kwargs["deadline"] for invocation in execute.call_args_list] == [
        work_limit,
        work_limit,
        START + BUDGET if reserve_reached else work_limit,
    ]
    assert runtime.observer.publish.call_args.args[:2] == ("ReconcilePositionDeferred", 5)
    logger.info.assert_called_once_with(
        "reconcile_group", extra={"group": 0, "visited": 3, "deferred": 5, "failed": 0, "pages": 3}
    )


def test_round_rotates_so_deferred_positions_run_first_next_minute() -> None:
    clock = MemoryClock(START)
    worker = ReconciliationRound(4, clock, ENVIRONMENT, RecordingTransitionObserver())
    visited: list[int] = []

    def visit(shard: int, monitor: bool, deadline: datetime) -> int:
        visited.append(shard)
        clock.advance(BUDGET)
        return 1

    worker.run(0, START + BUDGET, visit)
    clock.advance(timedelta(minutes=1) - BUDGET)
    worker.run(0, clock.now() + BUDGET, visit)
    assert visited == [0, 4]


def test_round_isolates_a_failing_position_and_continues() -> None:
    clock = MemoryClock(START)
    store = MemoryStateStore()
    observer = RecordingTransitionObserver()
    worker = ReconciliationRound(4, clock, ENVIRONMENT, observer)

    def visit(shard: int, monitor: bool, deadline: datetime) -> int:
        window = ReconciliationWindow(store, clock, ENVIRONMENT, shard)
        return window.run(lambda keys: None, lookahead=BUDGET if monitor else timedelta())

    def query(shard: str, until_ms: int, cursor: DueCursor | None) -> DuePage:
        if shard.endswith("#04") and until_ms == int(START.timestamp() * 1000):
            raise TimeoutError
        return DuePage((StateKey("SYNTHETIC", "PENDING"),), None)

    with patch.object(store, "query_due", side_effect=query):
        assert worker.run(0, START + BUDGET, visit) == (8, 0, 1, 7)
    assert observer.metrics == ["ReconcileRecordFailure"]
    keys = [
        StateKey(f"RECONCILE#{ENVIRONMENT}", f"{mode}#{shard:02d}")
        for mode in ("WORK", "WATCH")
        for shard in range(0, 16, 4)
    ]
    assert all((store.get_strong(key) is None) == (key.sort_key == "WORK#04") for key in keys)
    with patch.object(
        store, "query_due", return_value=DuePage((StateKey("SYNTHETIC", "PENDING"),), None)
    ):
        assert visit(4, False, START + BUDGET) == 1


def test_legacy_position_event_reconciles_its_position() -> None:
    runtime = Mock(environment=ENVIRONMENT, clock=MemoryClock(START))
    runtime.store.get_strong.return_value = None
    runtime.store.query_due.return_value = DuePage((), None)
    with patch.object(reconcile, "_runtime", return_value=(runtime, Mock())):
        reconcile.handler({"shard": 7, "monitor": True, "cursor": None}, None)
    runtime.store.get_strong.assert_called_once_with(
        StateKey(f"RECONCILE#{ENVIRONMENT}", "WATCH#07")
    )


def test_round_keeps_watch_progress_under_sustained_work() -> None:
    clock = MemoryClock(START)
    worker = ReconciliationRound(4, clock, ENVIRONMENT, RecordingTransitionObserver())
    work: list[tuple[int, datetime]] = []
    watch: list[tuple[int, datetime]] = []

    def execute(shard: int, monitor: bool, deadline: datetime) -> int:
        visits = watch if monitor else work
        visits.append((shard, deadline))
        clock.advance(timedelta(seconds=1 if monitor else 15))
        return 1

    worker.run(0, START + BUDGET, execute)
    limit = START + timedelta(seconds=30)
    assert work == [(0, limit), (4, limit)]
    assert watch and watch[0][0] == 0
    assert all(deadline == START + BUDGET for shard, deadline in watch)
    following = START + timedelta(minutes=1)
    clock.advance(following - clock.now())
    watch.clear()
    worker.run(0, following + BUDGET, execute)
    assert watch[0] == (4, following + BUDGET)


def test_bulk_and_checkout_have_independent_work_and_watch_budgets() -> None:
    clock = MemoryClock(START)
    worker = ReconciliationRound(4, clock, ENVIRONMENT, RecordingTransitionObserver())
    deadlines: list[tuple[bool, int]] = []

    def consume(shard: int, monitor: bool, deadline: datetime) -> int:
        assert shard == 0
        deadlines.append((monitor, int((deadline - START).total_seconds())))
        clock.advance(deadline - clock.now())
        return 1

    worker.run(0, START + BUDGET, consume, bulk=consume)
    assert deadlines == [(False, 15), (False, 30), (True, 35), (True, 40)]


def test_bulk_failure_reports_the_bulk_checkpoint() -> None:
    worker = ReconciliationRound(4, MemoryClock(START), ENVIRONMENT, RecordingTransitionObserver())

    def failure(shard: int, monitor: bool, deadline: datetime) -> int:
        if shard == 4:
            raise TimeoutError
        return 0

    with patch.object(reconciliation_round, "report_failure") as report:
        worker.run(0, START + BUDGET, Mock(return_value=0), bulk=failure)
    assert [entry.args[1].sort_key for entry in report.call_args_list] == ["WORK#B04", "WATCH#B04"]


def _flood(clock: MemoryClock) -> tuple[MemoryStateStore, StateKey]:
    issuers = ("busy", "second", "third", "fourth")
    groups = BulkRecoveryGroups(tuple(sha256(issuer.encode()).hexdigest() for issuer in issuers))
    store = MemoryStateStore(isolate_bulk=True, bulk_groups=groups)
    instant = epoch_ms(clock.now())
    backlog = 10000

    def admission(number: int) -> StatePut:
        key = StateKey(f"ADMISSION#{number}", "STATE")
        due = number if number < backlog else instant - int(number == backlog)
        owner = "second" if number == backlog else "busy"
        return StatePut(
            StateItem(
                key,
                {
                    "dueAt": due,
                    "dueShard": f"DUE#{ENVIRONMENT}#00",
                    "operation": "BATCH",
                    "issuerId": owner,
                },
            )
        )

    tuple(map(lambda number: store.transact((admission(number),)), range(backlog + 26)))
    return store, admission(backlog).key


def test_other_issuer_gets_both_modes_in_first_round_despite_ten_thousand_overdue() -> None:
    clock = MemoryClock(START)
    store, other = _flood(clock)
    clock.advance(timedelta(seconds=59))
    worker = ReconciliationRound(GROUP_COUNT, clock, ENVIRONMENT, RecordingTransitionObserver())
    visits: list[tuple[int, bool, datetime]] = []

    def run(group: int) -> None:
        def bulk(shard: int, monitor: bool, deadline: datetime) -> int:
            def observe(keys: tuple[StateKey, ...]) -> None:
                if other in keys:
                    visits.append((group, monitor, clock.now()))
                if group == 0 and keys:
                    clock.advance(timedelta(seconds=16))

            window = ReconciliationWindow(store, clock, ENVIRONMENT, shard, bulk=True)
            ahead = ADMISSION_TIMEOUT if monitor else timedelta()
            return window.run(observe, lookahead=ahead, deadline=deadline)

        worker.run(group, clock.now() + BUDGET, lambda shard, monitor, deadline: 0, bulk=bulk)

    tuple(map(run, range(GROUP_COUNT)))
    assert [(group, monitor) for group, monitor, when in visits] == [(1, False), (1, True)]
    assert all(
        when - START + timedelta(milliseconds=1) < timedelta(minutes=2)
        for group, monitor, when in visits
    )


@pytest.mark.parametrize("scenario", ["complete", "truncated", "failed"])
def test_dev_group_reads_checkpoints_once_and_preserves_all_due_queries(scenario: str) -> None:
    store = Mock(wraps=MemoryStateStore())
    if scenario == "truncated":
        store.query_strong.return_value = StatePage((), "WATCH#00")
    if scenario == "failed":
        store.query_strong.side_effect = TimeoutError
    observer = RecordingTransitionObserver()
    runtime = Mock(
        environment=ENVIRONMENT,
        settings={"RECONCILE_FANOUT": "4", "DEPLOYMENT_ENVIRONMENT": DEV_CELCER},
        clock=MemoryClock(START),
        store=store,
        observer=observer,
    )
    with patch.object(reconcile, "_runtime", return_value=(runtime, Mock())):
        reconcile.handler({"group": 0}, None)

    assert store.query_strong.call_count == 1
    assert store.get_strong.call_count == (0 if scenario == "complete" else 16)
    assert observer.metrics == ([] if scenario == "complete" else ["ReconcileRecordFailure"])
    assert store.query_due.call_count == 16
    assert {entry.args[:2] for entry in store.query_due.call_args_list} == {
        (f"DUE#{ENVIRONMENT}#{lane}{shard:02d}", epoch_ms(START + lookahead))
        for lane in ("", "B")
        for shard in range(0, DUE_SHARDS, 4)
        for lookahead in (timedelta(), ADMISSION_TIMEOUT)
    }
