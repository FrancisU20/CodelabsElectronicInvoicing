from dataclasses import dataclass

from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class StatePatch:
    key: StateKey
    changes: StateChanges
    any_condition: tuple[StateCondition, ...] = ()
