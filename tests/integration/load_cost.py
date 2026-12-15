from dataclasses import dataclass, fields
from decimal import Decimal
from typing import Self

from tests.integration.idle_cost import IdleCost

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
    table_storage_gb_months: Decimal = Decimal(0)
    backup_gb_months: Decimal = Decimal(0)
    replica_gb: Decimal = Decimal(0)
    replication_requests: Decimal = Decimal(0)
    kms_requests: Decimal = Decimal(0)
    api_requests: Decimal = Decimal(0)
    transfer_gb: Decimal = Decimal(0)
    fixed_usd: Decimal = Decimal(0)
    other_components: tuple[tuple[str, Decimal], ...] = ()
    seconds: int = 0

    def __post_init__(self) -> None:
        if any(not amount.is_finite() or amount < 0 for amount in self.units()):
            raise ValueError("Invalid cost component")

        if self.other or self.other_components:
            entries = dict(self.other_components)
            if (
                len(entries) != len(self.other_components)
                or any(
                    not name.strip() or not cost.is_finite() or cost <= 0
                    for name, cost in entries.items()
                )
                or sum(entries.values(), Decimal(0)) != self.other
            ):
                raise ValueError("Unclassified cost component")

    def units(self) -> tuple[Decimal, ...]:
        return tuple(
            getattr(self, field.name)
            for field in fields(self)
            if field.name not in {"other_components", "seconds", "other", "fixed_usd"}
        )

    def per_thousand(
        self, prices: Self, size: int, terminal: int, idle: IdleCost | None = None
    ) -> Decimal:
        if size <= 0 or terminal != size:
            raise ValueError("Incomplete load")
        total = sum(
            (quantity * rate for quantity, rate in zip(self.units(), prices.units(), strict=True)),
            Decimal(0),
        )
        if prices.other or prices.fixed_usd:
            raise ValueError("Unexpected fixed tariff")
        if idle is None and (self.seconds or self.fixed_usd):
            raise ValueError("Missing idle baseline")
        baseline = idle.total(self.seconds) if idle else Decimal(0)
        variable = total + self.fixed_usd + self.other - baseline
        if variable < 0:
            raise ValueError("Idle cost exceeds load cost")
        return variable * THOUSAND / terminal
