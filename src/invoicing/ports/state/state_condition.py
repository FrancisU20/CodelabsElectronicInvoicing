from dataclasses import dataclass, field

from invoicing.ports.state.state_value import StateScalar


@dataclass(frozen=True, slots=True)
class StateCondition:
    item_exists: bool | None = None
    equal: dict[str, StateScalar] = field(default_factory=dict)
    absent: frozenset[str] = frozenset()
    less_than: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.item_exists is None and not (self.equal or self.absent or self.less_than):
            raise ValueError("A state condition must include a predicate")
