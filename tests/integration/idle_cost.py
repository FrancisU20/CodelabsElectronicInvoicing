from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class IdleCost:
    seconds: int
    metrics: Decimal
    alarms: Decimal
    keys: Decimal
    secrets: Decimal
    polling: Decimal

    def total(self, seconds: int) -> Decimal:
        if self.seconds != seconds or seconds <= 0:
            raise ValueError("Different observation windows")
        amounts = (self.metrics, self.alarms, self.keys, self.secrets, self.polling)
        if any(not amount.is_finite() or amount < 0 for amount in amounts):
            raise ValueError("Invalid idle cost")
        return sum(amounts, Decimal(0))
