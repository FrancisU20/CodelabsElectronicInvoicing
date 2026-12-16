from collections.abc import Iterator
from datetime import datetime
from typing import Protocol

from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore


class TableRecovery(Protocol):
    def restore(self, source: str, destination: str, point: datetime) -> None: ...

    def validate(self, source: str, destination: str, point: datetime) -> None: ...

    def inventory(self, table: str) -> Iterator[tuple[StateKey, bool]]: ...

    def state(self, table: str) -> StateStore: ...
