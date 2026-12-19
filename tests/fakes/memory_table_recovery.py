from collections.abc import Iterator
from datetime import datetime

from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.fakes.memory_state_store import MemoryStateStore


class MemoryTableRecovery:
    def __init__(self, source: str, snapshot: tuple[StateItem, ...]) -> None:
        self.source = source
        self.snapshot = snapshot
        self.origin = MemoryStateStore()
        self.restored = MemoryStateStore()
        self.origin.transact(tuple(map(StatePut, snapshot)))
        self.binding: tuple[ObjectStore, str, int, datetime] | None = None
        self.cut: tuple[str, datetime] | None = None

    def require_context(
        self, objects: ObjectStore, prefix: str, generation: int, point: datetime
    ) -> None:
        binding = (objects, prefix, generation, point)
        if self.binding is not None and self.binding != binding:
            raise ValueError("Conflicting PITR context")
        self.binding = binding

    def verify_origin(self, source: str, destination: str, point: datetime) -> None:
        self.validate(source, destination, point)

    def require_stream(self, destination: str, stream: str) -> None:
        if self.cut is None or self.cut[0] != destination or stream != "destination-stream":
            raise ValueError("Wrong recovery stream")

    def restore(self, source: str, destination: str, point: datetime) -> None:
        if source != self.source or source == destination:
            raise ValueError("Invalid recovery target")
        if self.cut is None:
            self.restored.transact(tuple(map(StatePut, self.snapshot)))
            self.cut = destination, point
        self.validate(source, destination, point)

    def validate(self, source: str, destination: str, point: datetime) -> None:
        if source != self.source or self.cut != (destination, point):
            raise ValueError("Recovery target mismatch")

    def inventory(self, table: str) -> Iterator[tuple[StateKey, bool]]:
        store = self.state(table)
        return ((record.key, "expiresAt" in record.attributes) for record in store.snapshot())

    def state(self, table: str) -> MemoryStateStore:
        if self.source == table:
            return self.origin
        if self.cut and self.cut[0] == table:
            return self.restored
        raise ValueError("Unknown recovery target")
