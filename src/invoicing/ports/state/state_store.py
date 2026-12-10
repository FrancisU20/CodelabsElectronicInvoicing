from typing import Protocol

from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_page import StatePage
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange

type StateOperation = StateCheck | StateDelete | StatePatch | StatePut


class StateStore(Protocol):
    def get_strong(self, key: StateKey) -> StateItem | None: ...

    def query_strong(
        self, key_range: StateRange, *, limit: int, after: str | None = None
    ) -> StatePage: ...

    def transact(self, operations: tuple[StateOperation, ...]) -> None: ...
