from copy import deepcopy
from functools import partial
from threading import Lock

from invoicing.application.due_index import isolate_due
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.bulk_recovery_groups import UNASSIGNED_GROUPS, BulkRecoveryGroups
from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.due_page import DuePage
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_page import StatePage
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import DUE_PAGE_SIZE as DUE_PAGE_SIZE
from invoicing.ports.state.state_store import TRANSACTION_ITEM_LIMIT, StateOperation
from invoicing.ports.state.state_value import StateValue
from tests.fakes.scripted_write_conflicts import ScriptedWriteConflicts


class MemoryStateStore:
    def __init__(
        self,
        *,
        deferred_feed: bool = False,
        isolate_bulk: bool = False,
        bulk_groups: BulkRecoveryGroups = UNASSIGNED_GROUPS,
        transaction_limit: int = TRANSACTION_ITEM_LIMIT,
    ) -> None:
        self._transaction_limit = transaction_limit
        if bulk_groups.slots and not isolate_bulk:
            raise ValueError("Recovery groups require isolated bulk processing")
        self.bulk_groups = bulk_groups
        self.isolate_bulk = isolate_bulk
        self.deferred_feed = deferred_feed
        self._items: dict[StateKey, StateItem] = {}
        self._lock = Lock()
        self._conflicts = ScriptedWriteConflicts()

    @property
    def transaction_limit(self) -> int:
        return self._transaction_limit

    def arm_write_conflicts(self, count: int) -> None:
        with self._lock:
            self._conflicts.arm(count)

    def snapshot(self) -> tuple[StateItem, ...]:
        with self._lock:
            return deepcopy(tuple(self._items.values()))

    def get_strong(self, key: StateKey) -> StateItem | None:
        with self._lock:
            return deepcopy(self._items.get(key))

    def query_strong(
        self, key_range: StateRange, *, limit: int, after: str | None = None
    ) -> StatePage:
        if type(limit) is not int or limit < 1:
            raise ValueError("Query limit must be positive")
        with self._lock:
            matching = sorted(
                key.sort_key
                for key in self._items
                if key.partition_key == key_range.partition_key
                and key_range.lower_sort_key <= key.sort_key <= key_range.upper_sort_key
                and (after is None or key.sort_key > after)
            )
            page_keys = matching[:limit]
            page_items = tuple(
                deepcopy(self._items[StateKey(key_range.partition_key, sort_key)])
                for sort_key in page_keys
            )
            if key_range.equal is not None:
                field, expected = key_range.equal
                page_items = tuple(
                    row for row in page_items if row.attributes.get(field) == expected
                )
            return StatePage(page_items, page_keys[-1] if len(page_keys) == limit else None)

    def transact(self, operations: tuple[StateOperation, ...]) -> None:
        if self.isolate_bulk:
            operations = tuple(map(partial(isolate_due, groups=self.bulk_groups), operations))
        with self._lock:
            self._conflicts.raise_if_armed()
            keys = {operation.key for operation in operations}
            if not 1 <= len(operations) <= self.transaction_limit or len(keys) != len(operations):
                raise ValueError(
                    f"Transaction requires 1 to {self.transaction_limit} distinct item keys"
                )
            if not all(self._allows(operation) for operation in operations):
                raise PreconditionFailed("State transaction condition failed")
            replacements = {
                operation.key: self._replacement(operation)
                for operation in operations
                if not isinstance(operation, StateCheck)
            }
            writes = {key: entry for key, entry in replacements.items() if entry is not None}
            deletions = replacements.keys() - writes.keys()
            tuple(self._items.pop(key, None) for key in deletions)
            self._items.update(writes)

    def query_due(
        self,
        shard: str,
        until_ms: int,
        cursor: DueCursor | None,
        *,
        newest_since: int | None = None,
    ) -> DuePage:
        after = _due_order(cursor) if cursor is not None else None
        with self._lock:
            matching = sorted(
                (
                    DueCursor(due, entry.key)
                    for entry in self._items.values()
                    if entry.attributes.get("dueShard") == shard
                    and type(due := entry.attributes.get("dueAt")) is int
                    and due <= until_ms
                    and (newest_since is None or due >= newest_since)
                ),
                key=_due_order,
                reverse=newest_since is not None,
            )
        window = tuple(
            entry
            for entry in matching
            if after is None
            or (
                _due_order(entry) < after if newest_since is not None else _due_order(entry) > after
            )
        )[: DUE_PAGE_SIZE + 1]
        page = window[:DUE_PAGE_SIZE]
        return DuePage(
            tuple(entry.key for entry in page), page[-1] if len(window) > DUE_PAGE_SIZE else None
        )

    def _allows(self, operation: StateOperation) -> bool:
        if not operation.any_condition:
            return True
        current = self._items.get(operation.key)
        return any(_matches(condition, current) for condition in operation.any_condition)

    def _replacement(self, operation: StatePut | StateDelete | StatePatch) -> StateItem | None:
        match operation:
            case StatePut():
                return deepcopy(operation.state_item)
            case StateDelete():
                return None
            case StatePatch():
                return _patched(operation, self._items.get(operation.key))


def _matches(condition: StateCondition, current: StateItem | None) -> bool:
    if condition.item_exists is not None and condition.item_exists != (current is not None):
        return False
    attributes = current.attributes if current is not None else {}
    return (
        condition.absent.isdisjoint(attributes)
        and all(
            name in attributes
            and (type(attributes[name]) is bool) == (type(expected) is bool)
            and attributes[name] == expected
            for name, expected in condition.equal.items()
        )
        and all(
            type(actual := attributes.get(name)) is int and actual < threshold
            for name, threshold in condition.less_than.items()
        )
    )


def _due_order(cursor: DueCursor) -> tuple[int, str, str]:
    return cursor.due_at, cursor.key.partition_key, cursor.key.sort_key


def _patched(operation: StatePatch, current: StateItem | None) -> StateItem:
    changes = operation.changes
    current_attributes = current.attributes if current is not None else {}
    attributes = {
        name: value for name, value in current_attributes.items() if name not in changes.remove
    }
    attributes.update(deepcopy(changes.assign))
    attributes.update(
        {
            name: _increment(attributes.get(name, 0), offset)
            for name, offset in changes.increment.items()
        }
    )
    return StateItem(operation.key, attributes)


def _increment(value: StateValue, offset: int) -> int:
    if type(value) is not int or type(offset) is not int:
        raise ValueError("State increments require integer values")
    return value + offset
