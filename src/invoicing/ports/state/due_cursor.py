from dataclasses import dataclass

from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class DueCursor:
    due_at: int
    key: StateKey
