from datetime import UTC, datetime, timedelta

import pytest

from infra.state_access import GET, UPDATE, WORKER_ACCESS, worker_access
from invoicing.application.due_index import epoch_ms
from invoicing.application.reconciliation_window import PAGE_BUDGET, ReconciliationWindow
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_state_store import DUE_PAGE_SIZE, MemoryStateStore

pytestmark = pytest.mark.arch("§7.1 §8 §10.4")
ENVIRONMENT = FiscalEnvironment.CERTIFICATION
SHARD = f"DUE#{ENVIRONMENT}#00"
MINUTE = timedelta(minutes=1)


def _pending(number: int, due: int) -> StatePut:
    key = StateKey(f"SYNTHETIC#{number}", "PENDING")
    return StatePut(StateItem(key, {"dueAt": due, "dueShard": SHARD}))


def _window(size: int) -> tuple[ReconciliationWindow, MemoryClock]:
    clock = MemoryClock(datetime(2026, 1, 1, tzinfo=UTC))
    store = MemoryStateStore()
    tuple(map(lambda number: store.transact((_pending(number, number),)), range(size)))
    return ReconciliationWindow(store, clock, ENVIRONMENT, 0), clock


def test_reconciliation_resumes_after_a_budget_without_chasing_new_due_records() -> None:
    window, clock = _window(DUE_PAGE_SIZE * PAGE_BUDGET + 1)
    visited: list[StateKey] = []
    assert window.run(visited.extend) == PAGE_BUDGET
    assert window.run(visited.extend) == 0
    new = _pending(999, epoch_ms(clock.now() + MINUTE))
    window.store.transact((new,))
    clock.advance(MINUTE)
    assert window.run(visited.extend) == 1
    assert len(set(visited)) == len(visited) == DUE_PAGE_SIZE * PAGE_BUDGET + 1
    assert new.key not in visited
    clock.advance(MINUTE)
    window.run(visited.extend)
    clock.advance(MINUTE)
    window.run(visited.extend)
    assert new.key in visited


def test_failed_page_is_replayed_without_repeating_its_predecessor() -> None:
    window, clock = _window(DUE_PAGE_SIZE + 1)
    visited: list[StateKey] = []

    def fail(keys: tuple[StateKey, ...]) -> None:
        if visited:
            raise TimeoutError
        visited.extend(keys)

    with pytest.raises(TimeoutError):
        window.run(fail)
    assert window.run(visited.extend) == 0
    clock.advance(MINUTE)
    assert window.run(visited.extend) == 1
    assert len(set(visited)) == len(visited) == DUE_PAGE_SIZE + 1


def test_late_owner_cannot_overwrite_a_newer_reconciliation_checkpoint() -> None:
    window, clock = _window(1)
    visited: list[StateKey] = []

    def overlap(keys: tuple[StateKey, ...]) -> None:
        assert window.run(visited.extend) == 0
        assert window.run(visited.extend, lookahead=MINUTE) == 1
        clock.advance(MINUTE)
        assert window.run(visited.extend) == 1

    assert window.run(overlap) == 0
    assert len(visited) == 2


def test_reconciliation_checkpoint_access_is_exclusive_and_environment_scoped() -> None:
    grants = {
        (worker, action, partition)
        for worker in WORKER_ACCESS
        for action, partitions in worker_access(worker, "fixture", ENVIRONMENT).items()
        for partition in partitions
        if partition.startswith("RECONCILE")
    }
    assert grants == {
        ("reconciler", action, f"RECONCILE#{ENVIRONMENT}") for action in (GET, UPDATE)
    }
