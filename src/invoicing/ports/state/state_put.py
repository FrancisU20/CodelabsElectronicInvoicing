from dataclasses import dataclass

from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class StatePut:
    state_item: StateItem
    any_condition: tuple[StateCondition, ...] = ()

    @property
    def key(self) -> StateKey:
        return self.state_item.key
