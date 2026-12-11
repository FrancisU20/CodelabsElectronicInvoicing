from collections.abc import Callable
from dataclasses import dataclass

from invoicing.ports.state.state_store import StateOperation


@dataclass(frozen=True, slots=True)
class OutboxEffect:
    operations: tuple[StateOperation, ...] = ()
    retry_at: int | None = None
    after_commit: Callable[[], None] | None = None
