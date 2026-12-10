from dataclasses import dataclass

from invoicing.ports.state.state_item import StateItem


@dataclass(frozen=True, slots=True)
class StatePage:
    items: tuple[StateItem, ...]
    next_sort_key: str | None
