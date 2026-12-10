from dataclasses import dataclass

from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_value import StateValue


@dataclass(frozen=True, slots=True)
class StateItem:
    key: StateKey
    attributes: dict[str, StateValue]
