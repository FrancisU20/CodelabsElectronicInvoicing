import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, call

import pytest

from infra.state_access import GET, UPDATE, WORKER_ACCESS, worker_access
from invoicing.application.admission.admission_records import admission_state_key
from invoicing.application.due_index import epoch_ms
from invoicing.application.due_reconciler import DueReconciler
from invoicing.application.reconciliation_window import ReconciliationWindow
from invoicing.composition.reconcile import _watch_admissions
from invoicing.domain.batch_row import row_document_id
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_value import StateValue
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_state_store import DUE_PAGE_SIZE, MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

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
    window, clock = _window(DUE_PAGE_SIZE * 4 + 1)
    visited: list[StateKey] = []
    assert window.run(visited.extend) == 4
    assert window.run(visited.extend) == 0
    new = _pending(999, epoch_ms(clock.now() + MINUTE))
    window.store.transact((new,))
    clock.advance(MINUTE)
    assert window.run(visited.extend) == 1
    assert len(set(visited)) == len(visited) == DUE_PAGE_SIZE * 4 + 1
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


def test_reconciliation_page_isolates_a_failing_record_and_keeps_it_due(
    caplog: pytest.LogCaptureFixture,
) -> None:
    window, clock = _window(0)
    keys = tuple(StateKey(f"DOC#{number}", "INTENT#synthetic") for number in range(3))
    window.store.transact(
        tuple(
            StatePut(StateItem(key, {"dueAt": number, "dueShard": SHARD}))
            for number, key in enumerate(keys)
        )
    )
    observer = RecordingTransitionObserver()
    publisher = Mock()

    def process(key: StateKey, environment: FiscalEnvironment) -> bool:
        if key == keys[1]:
            raise ValueError("sensitive")
        window.store.transact((StateDelete(key),))
        return True

    publisher.reconcile.side_effect = process
    worker = DueReconciler(window.store, Mock(), publisher, clock, observer=observer)

    def visit(records: tuple[StateKey, ...]) -> None:
        worker.reconcile_page(ENVIRONMENT, records)

    assert window.run(visit) == 1
    assert observer.metrics == ["ReconcileRecordFailure"]
    (failure,) = caplog.records
    assert failure.message == "reconcile_record_failure" and "sensitive" not in caplog.text
    assert re.fullmatch("[a-f0-9]{12}", vars(failure)["keyHash"])
    assert vars(failure)["error_type"] == "ValueError"
    clock.advance(MINUTE)
    assert window.run(visit) == 1
    assert publisher.reconcile.call_args_list == [
        call(key, ENVIRONMENT) for key in (*keys, keys[1])
    ]


def test_reconciliation_page_serves_interactive_records_before_bulk_ones() -> None:
    window, clock = _window(0)
    publisher = Mock()
    publisher.reconcile.return_value = True
    worker = DueReconciler(window.store, Mock(), publisher, clock)
    first, second = (
        StateKey("DOC#" + row_document_id("0" * 26, number), "INTENT#send") for number in (1, 2)
    )
    checkout = StateKey("DOC#checkout", "INTENT#send")
    assert worker.reconcile_page(ENVIRONMENT, (first, second, checkout)) == 3
    assert publisher.reconcile.call_args_list == [
        call(key, ENVIRONMENT) for key in (checkout, first, second)
    ]


@pytest.mark.parametrize("broken", ["position", "version", "horizon", "list", "dict"])
def test_invalid_checkpoint_restarts_the_pass_without_operator_repair(
    broken: str, caplog: pytest.LogCaptureFixture
) -> None:
    window, _ = _window(1)
    observer = RecordingTransitionObserver()
    window = replace(window, observer=observer)
    key = StateKey(f"RECONCILE#{ENVIRONMENT}", "WORK#00")
    collections: dict[str, StateValue] = {"list": [], "dict": {}}
    field = "version" if broken in collections else broken
    stored = StateItem(
        key, {"version": 3, "leaseUntil": 0, "window": 1, field: collections.get(broken, "invalid")}
    )
    window.store.transact((StatePut(stored),))
    visited: list[StateKey] = []
    if broken in collections:
        with pytest.raises(ValueError, match="Non-scalar checkpoint version"):
            window.run(visited.extend)
        assert observer.metrics == ["ReconcileRecordFailure"]
        assert window.store.get_strong(key) == stored
        assert not visited
        return
    assert window.run(visited.extend) == 1
    assert visited == [_pending(0, 0).key]
    assert observer.metrics == ["ReconcileRecordFailure"]
    assert "reconcile_checkpoint_invalid" in caplog.text
    repaired = window.store.get_strong(key)
    assert repaired and repaired.attributes["version"] != stored.attributes["version"]
    assert broken == "version" or broken not in repaired.attributes
    assert window.run(visited.extend) == 0


def test_watch_page_isolates_a_failing_admission(caplog: pytest.LogCaptureFixture) -> None:
    keys = tuple(map(admission_state_key, ("alpha", "beta", "gamma")))
    observer = RecordingTransitionObserver()
    runtime = Mock(environment=ENVIRONMENT, observer=observer)
    runtime.store.get_strong.side_effect = [None, ValueError("unreadable admission"), None]

    _watch_admissions(runtime, keys)

    assert runtime.store.get_strong.call_args_list == [call(key) for key in keys]
    assert observer.metrics == ["ReconcileRecordFailure"]
    (failure,) = caplog.records
    assert failure.message == "reconcile_record_failure"
    assert re.fullmatch("[a-f0-9]{12}", vars(failure)["keyHash"])
    assert vars(failure)["error_type"] == "ValueError"
    assert "unreadable admission" not in caplog.text and "beta" not in caplog.text


def test_window_stops_between_pages_at_the_deadline_and_releases_the_lease() -> None:
    window, clock = _window(2 * DUE_PAGE_SIZE + 1)
    visited: list[StateKey] = []
    budget = timedelta(seconds=40)

    def process(keys: tuple[StateKey, ...]) -> None:
        visited.extend(keys)
        clock.advance(budget)

    assert window.run(process, deadline=clock.now() + budget) == 1
    checkpoint = window.store.get_strong(StateKey(f"RECONCILE#{ENVIRONMENT}", "WORK#00"))
    assert checkpoint is not None
    assert checkpoint.attributes["leaseUntil"] == 0
    assert "position" in checkpoint.attributes
    assert len(visited) == DUE_PAGE_SIZE
    clock.advance(MINUTE - budget)
    assert window.run(visited.extend) == 2
    assert len(visited) == len(set(visited)) == 2 * DUE_PAGE_SIZE + 1
