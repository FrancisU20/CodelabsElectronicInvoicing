from dataclasses import dataclass

from invoicing.application.document_effects import ABSENT
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem


@dataclass(frozen=True, slots=True)
class ReputationEpoch:
    number: int = 0
    since: int = 0

    @classmethod
    def read(cls, row: StateItem | None) -> "ReputationEpoch":
        if row is None:
            return cls()
        match row.attributes:
            case {"epoch": int(number), "since": int(since)} if (
                type(number) is int and type(since) is int
            ):
                return cls(number, since)
        raise ValueError("Invalid reputation epoch")

    @property
    def condition(self) -> StateCondition:
        return StateCondition(equal={"epoch": self.number}) if self.number else ABSENT
