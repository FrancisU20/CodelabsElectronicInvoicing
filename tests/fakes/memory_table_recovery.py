from collections.abc import Iterator
from datetime import datetime

from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recovery_state_view import RecoveryStateView


class MemoryTableRecovery:
    def __init__(
        self, source: str, snapshot: tuple[StateItem, ...], *, worker_generation: int | None = None
    ) -> None:
        self.worker_generation = worker_generation
        self.identity: str | None = None
        self.stream = "destination-stream"
        self._captured_generation: int | None = None
        self._permit: object | None = None
        self.source = source
        self.snapshot = snapshot
        self.origin = MemoryStateStore()
        self.restored = MemoryStateStore()
        self.origin.transact(tuple(map(StatePut, snapshot)))
        self.binding: tuple[ObjectStore, str, int, datetime] | None = None
        self.cut: tuple[str, datetime] | None = None

    def revoke(self) -> None:
        self._permit = None

    def require_context(
        self, objects: ObjectStore, prefix: str, generation: int, point: datetime
    ) -> None:
        binding = (objects, prefix, generation, point)
        if self.binding is not None and self.binding != binding:
            raise ValueError("Conflicting PITR context")
        self.binding = binding

    def verify_origin(self, source: str, destination: str, point: datetime) -> None:
        self._require_target(source, destination, point)

    def require_stream(self, destination: str, stream: str, *, identity: str | None = None) -> None:
        if identity is not None and identity != self.identity:
            self.revoke()
            raise ValueError("Unexpected recovery table identity")
        if self.cut is None or self.cut[0] != destination or stream != self.stream:
            raise ValueError("Wrong recovery stream")

    def restore(self, source: str, destination: str, point: datetime) -> None:
        if source != self.source or source == destination:
            raise ValueError("Invalid recovery target")
        if self.cut is None:
            self.restored.transact(tuple(map(StatePut, self.snapshot)))
            self._captured_generation = self.worker_generation
            self.cut = destination, point
        self._require_target(source, destination, point)

    def validate(self, source: str, destination: str, point: datetime) -> None:
        self._require_target(source, destination, point)
        if self._permit is None:
            self._permit = object()

    def _require_target(self, source: str, destination: str, point: datetime) -> None:
        if self._captured_generation != self.worker_generation:
            self.revoke()
            raise ValueError("Conflicting PITR worker generation")
        if source != self.source or self.cut != (destination, point):
            self.revoke()
            raise ValueError("Recovery target mismatch")

    def inventory(self, table: str) -> Iterator[tuple[StateKey, bool]]:
        store = self._store(table)
        return ((record.key, "expiresAt" in record.attributes) for record in store.snapshot())

    def state(self, table: str) -> RecoveryStateView:
        permit = self._permit
        if permit is None:
            raise PermissionError("Missing physical recovery validation")
        return RecoveryStateView(
            self._store(table), lambda: table != self.source and self._permit is permit
        )

    def _store(self, table: str) -> MemoryStateStore:
        if self.source == table:
            return self.origin
        if self.cut and self.cut[0] == table:
            return self.restored
        raise ValueError("Unknown recovery target")
