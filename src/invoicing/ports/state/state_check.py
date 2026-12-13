from dataclasses import dataclass

from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class StateCheck:
    key: StateKey
    any_condition: tuple[StateCondition, ...]

    def __post_init__(self) -> None:
        if not self.any_condition:
            raise ValueError("A state check requires at least one condition")
