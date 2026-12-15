from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from tests.acceptance.bulk_ladder import BulkStep, next_level

pytestmark = pytest.mark.arch("§8 §17 P-15")
START = datetime(2026, 1, 1, tzinfo=UTC)
FIRST = BulkStep(100, START, START + timedelta(seconds=100), 100, 100, 0, 0, True, (300.0,) * 20)


@pytest.mark.parametrize(
    "unsafe",
    [
        replace(FIRST, outstanding=1),
        replace(FIRST, errors=1),
        replace(FIRST, receipts=101),
        replace(FIRST, isolated=False),
        replace(FIRST, checkout_ms=(1000.0,) * 20),
        replace(FIRST, authorized=99),
        replace(FIRST, rows=500, authorized=500, receipts=500),
    ],
)
def test_bulk_ladder_requires_a_clean_previous_step(unsafe: BulkStep) -> None:
    assert next_level((FIRST,)) == 500
    assert FIRST.verified_rate() == 1
    with pytest.raises(ValueError):
        next_level((unsafe,))
