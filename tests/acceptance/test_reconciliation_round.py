from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from invoicing.application.due_index import DUE_SHARDS
from invoicing.application.reconciliation_round import ReconciliationRound
from invoicing.application.reconciliation_window import ReconciliationWindow
from invoicing.composition import reconcile
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.due_page import DuePage
from invoicing.ports.state.state_key import StateKey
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

    def visit(shard: int, monitor: bool) -> int:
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


def test_round_defers_positions_after_the_deadline() -> None:
    runtime = Mock(environment=ENVIRONMENT, settings={"RECONCILE_FANOUT": "4"})
    runtime.clock = MemoryClock(START)

    def visit(*args: object, **kwargs: object) -> int:
        if execute.call_count == 3:
            runtime.clock.advance(BUDGET)
        return 1

    with (
        patch.object(reconcile, "_runtime", return_value=(runtime, Mock())),
        patch.object(ReconciliationWindow, "run", side_effect=visit) as execute,
        patch.object(reconcile, "LOGGER") as logger,
    ):
        reconcile.handler({"group": 0}, None)
    assert execute.call_count == 3
    assert runtime.observer.publish.call_args.args[:2] == ("ReconcilePositionDeferred", 5)
    logger.info.assert_called_once_with(
        "reconcile_group", extra={"group": 0, "visited": 3, "deferred": 5, "failed": 0, "pages": 3}
    )


def test_round_rotates_so_deferred_positions_run_first_next_minute() -> None:
    clock = MemoryClock(START)
    worker = ReconciliationRound(4, clock, ENVIRONMENT, RecordingTransitionObserver())
    visited: list[int] = []

    def visit(shard: int, monitor: bool) -> int:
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

    def visit(shard: int, monitor: bool) -> int:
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
        assert visit(4, False) == 1


def test_legacy_position_event_reconciles_its_position() -> None:
    runtime = Mock(environment=ENVIRONMENT, clock=MemoryClock(START))
    runtime.store.get_strong.return_value = None
    runtime.store.query_due.return_value = DuePage((), None)
    with patch.object(reconcile, "_runtime", return_value=(runtime, Mock())):
        reconcile.handler({"shard": 7, "monitor": True, "cursor": None}, None)
    runtime.store.get_strong.assert_called_once_with(
        StateKey(f"RECONCILE#{ENVIRONMENT}", "WATCH#07")
    )
