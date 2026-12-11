from dataclasses import dataclass

from invoicing.application.delivery.suspension_reason import SuspensionReason
from invoicing.ports.state.state_item import StateItem

MINIMUM_SENDS = 200
PERCENT_SCALE = 100
COMPLAINT_RATE_DIVISOR = 2_000
BOUNCE_PERCENT = 2


@dataclass(frozen=True, slots=True)
class ReputationTotals:
    sends: int
    bounces: int
    complaints: int

    @classmethod
    def sum(cls, rows: tuple[StateItem, ...]) -> "ReputationTotals":
        return cls(_total(rows, "sends"), _total(rows, "bounces"), _total(rows, "complaints"))

    @property
    def reason(self) -> SuspensionReason | None:
        if self.sends < MINIMUM_SENDS:
            return None
        if self.bounces * PERCENT_SCALE > self.sends * BOUNCE_PERCENT:
            return SuspensionReason.BOUNCE_RATE
        if self.complaints * COMPLAINT_RATE_DIVISOR > self.sends:
            return SuspensionReason.COMPLAINT_RATE
        return None


def _total(rows: tuple[StateItem, ...], field: str) -> int:
    return sum(value for row in rows if type(value := row.attributes.get(field)) is int)
