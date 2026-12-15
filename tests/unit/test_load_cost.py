from dataclasses import replace
from decimal import Decimal

import pytest

from tests.integration.idle_cost import IdleCost
from tests.integration.load_cost import LoadCost, manifest_puts

ZERO = Decimal(0)
BASE = LoadCost(*(ZERO,) * 15)


@pytest.mark.arch("§13")
def test_comparable_terminal_cost_separates_index_and_queue_retries() -> None:
    rates = replace(
        BASE,
        object_writes=Decimal("0.000005"),
        index_writes=Decimal("0.000000625"),
        queue_requests=Decimal("0.0000004"),
        fair_requests=Decimal("0.0000001"),
    )
    size = 500
    baseline = replace(
        BASE, object_writes=Decimal(manifest_puts(size, 2)), index_writes=Decimal(1000)
    )
    retries = replace(baseline, queue_requests=Decimal(500), fair_requests=Decimal(500))
    assert baseline.per_thousand(rates, size, size) == Decimal("0.07629")
    assert retries.per_thousand(rates, size, size) == Decimal("0.07679")
    with pytest.raises(ValueError, match="Incomplete"):
        retries.per_thousand(rates, size, size - 1)
    with pytest.raises(ValueError, match="Invalid"):
        replace(retries, table_reads=Decimal("NaN"))


@pytest.mark.arch("§13")
def test_comparable_terminal_cost_subtracts_the_idle_baseline() -> None:
    idle = IdleCost(
        300, Decimal("0.1"), Decimal("0.2"), Decimal("0.3"), Decimal("0.4"), Decimal("0.5")
    )
    sample = replace(BASE, seconds=300, fixed_usd=Decimal(1), api_requests=Decimal(2000))
    rates = replace(BASE, api_requests=Decimal("0.001"))
    assert sample.per_thousand(rates, 500, 500, idle) == Decimal(3)
    with pytest.raises(ValueError, match="windows"):
        sample.per_thousand(rates, 500, 500, replace(idle, seconds=301))


@pytest.mark.arch("§13")
def test_cost_rejects_unclassified_components() -> None:
    with pytest.raises(ValueError, match="Unclassified"):
        replace(BASE, other=Decimal(1))
    sample = replace(BASE, other=Decimal(1), other_components=(("retention", Decimal(1)),))
    assert sample.per_thousand(BASE, 500, 500) == Decimal(2)
