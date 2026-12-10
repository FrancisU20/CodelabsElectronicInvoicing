from dataclasses import dataclass, field

from invoicing.ports.state.state_value import StateValue


@dataclass(frozen=True, slots=True)
class StateChanges:
    assign: dict[str, StateValue] = field(default_factory=dict)
    remove: frozenset[str] = frozenset()
    increment: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        action_count = len(self.assign) + len(self.remove) + len(self.increment)
        if (
            not action_count
            or len(self.assign.keys() | self.remove | self.increment.keys()) != action_count
        ):
            raise ValueError("State changes require one action per affected attribute")
