from dataclasses import dataclass

from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class DuePage:
    keys: tuple[StateKey, ...]
    cursor: DueCursor | None
