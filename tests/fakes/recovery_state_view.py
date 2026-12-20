from collections.abc import Callable

from invoicing.ports.state.state_store import StateOperation
from tests.fakes.memory_state_store import MemoryStateStore


class RecoveryStateView:
    def __init__(self, store: MemoryStateStore, writable: Callable[[], bool]) -> None:
        self._store = store
        self._writable = writable
        self.isolate_bulk = store.isolate_bulk
        self.bulk_groups = store.bulk_groups
        self.deferred_feed = store.deferred_feed
        self.transaction_limit = store.transaction_limit
        self.get_strong = store.get_strong
        self.query_strong = store.query_strong
        self.query_due = store.query_due

    def transact(self, operations: tuple[StateOperation, ...]) -> None:
        if not self._writable():
            raise PermissionError("Inactive recovery writer")
        self._store.transact(operations)
