from typing import Protocol

from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.due_page import DuePage
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_page import StatePage
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange

TRANSACTION_ITEM_LIMIT = 100

type StateOperation = StateCheck | StateDelete | StatePatch | StatePut


class StateStore(Protocol):
    deferred_feed: bool

    @property
    def transaction_limit(self) -> int: ...

    def get_strong(self, key: StateKey) -> StateItem | None: ...

    def query_strong(
        self, key_range: StateRange, *, limit: int, after: str | None = None
    ) -> StatePage: ...

    def query_due(self, shard: str, until_ms: int, cursor: DueCursor | None) -> DuePage: ...

    def transact(self, operations: tuple[StateOperation, ...]) -> None: ...
