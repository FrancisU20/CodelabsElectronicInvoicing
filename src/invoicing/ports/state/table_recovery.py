from collections.abc import Iterator
from datetime import datetime
from typing import Protocol

from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore


class TableRecovery(Protocol):
    @property
    def worker_generation(self) -> int | None: ...

    def revoke(self) -> None: ...

    def require_context(
        self, objects: ObjectStore, prefix: str, generation: int, point: datetime
    ) -> None: ...

    def verify_origin(self, source: str, destination: str, point: datetime) -> None: ...

    def require_stream(
        self, destination: str, stream: str, *, identity: str | None = None
    ) -> None: ...

    def restore(self, source: str, destination: str, point: datetime) -> None: ...

    def validate(self, source: str, destination: str, point: datetime) -> None: ...

    def inventory(self, table: str) -> Iterator[tuple[StateKey, bool]]: ...

    def state(self, table: str) -> StateStore: ...
