from dataclasses import dataclass, fields
from decimal import Decimal
from typing import Self

THOUSAND = 1000


def manifest_puts(size: int, pins: int) -> int:
    if size <= 0 or pins not in (0, 1, 2):
        raise ValueError("Invalid manifest scope")
    return (13 + pins) * size + 4


@dataclass(frozen=True, slots=True)
class LoadCost:
    table_writes: Decimal
    index_writes: Decimal
    table_reads: Decimal
    index_reads: Decimal
    queue_requests: Decimal
    fair_requests: Decimal
    function_calls: Decimal
    function_gb_seconds: Decimal
    object_writes: Decimal
    object_reads: Decimal
    log_gb: Decimal
    email_recipients: Decimal
    attachment_gb: Decimal
    storage_gb_months: Decimal
    other: Decimal

    def __post_init__(self) -> None:
        if any(not amount.is_finite() or amount < 0 for amount in self.units()):
            raise ValueError("Invalid cost component")

    def units(self) -> tuple[Decimal, ...]:
        return tuple(getattr(self, field.name) for field in fields(self))

    def per_thousand(self, prices: Self, size: int, terminal: int) -> Decimal:
        if size <= 0 or terminal != size:
            raise ValueError("Incomplete load")
        total = sum(
            (quantity * rate for quantity, rate in zip(self.units(), prices.units(), strict=True)),
            Decimal(0),
        )
        return total * THOUSAND / terminal
