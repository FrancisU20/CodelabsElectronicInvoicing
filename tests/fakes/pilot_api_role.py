from collections.abc import Iterator
from contextlib import contextmanager
from fnmatch import fnmatchcase
from unittest.mock import patch

from invoicing.adapters.recovery.pilot_permissions import (
    CHECK,
    GET,
    INVOICE_READS,
    INVOICE_WRITES,
    PILOT_ADMISSIONS,
)
from invoicing.ports.objects.stored_object import StoredObject
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore

ACTIONS = {
    StatePut: "dynamodb:PutItem",
    StatePatch: "dynamodb:UpdateItem",
    StateCheck: CHECK,
}
READABLE_OBJECTS = (PILOT_ADMISSIONS, "signed/*", "authorized/*", "delivered/*")


@contextmanager
def pilot_api_role() -> Iterator[None]:
    read, write, load = (
        MemoryStateStore.get_strong,
        MemoryStateStore.transact,
        MemoryObjectStore.get,
    )

    def get_strong(store: MemoryStateStore, key: StateKey) -> StateItem | None:
        _require(key.partition_key, INVOICE_READS[GET])
        return read(store, key)

    def transact(store: MemoryStateStore, operations: tuple[StateOperation, ...]) -> None:
        tuple(map(_require_write, operations))
        write(store, operations)

    def get(
        store: MemoryObjectStore, key: str, *, version_id: str | None = None
    ) -> StoredObject | None:
        _require(key, READABLE_OBJECTS)
        return load(store, key, version_id=version_id)

    with (
        patch.object(MemoryStateStore, "get_strong", get_strong),
        patch.object(MemoryStateStore, "transact", transact),
        patch.object(MemoryObjectStore, "get", get),
    ):
        yield


def _require_write(operation: StateOperation) -> None:
    action = ACTIONS.get(type(operation), "dynamodb:DeleteItem")
    _require(operation.key.partition_key, INVOICE_WRITES.get(action, ()))


def _require(key: str, allowed: tuple[str, ...]) -> None:
    production = key.replace(SCOPE.environment, "PRODUCTION").replace(SCOPE.issuer_id, "codelabs")
    if not any(fnmatchcase(production, pattern) for pattern in allowed):
        raise PermissionError(production)
