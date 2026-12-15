from dataclasses import replace
from decimal import Decimal

import pytest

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
