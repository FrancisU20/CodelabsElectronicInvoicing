from dataclasses import dataclass

from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class StateDelete:
    key: StateKey
    any_condition: tuple[StateCondition, ...] = ()
