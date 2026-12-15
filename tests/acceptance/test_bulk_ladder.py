from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from tests.acceptance.bulk_ladder import BulkStep, next_level

pytestmark = pytest.mark.arch("§8 §17 P-15")
START = datetime(2026, 1, 1, tzinfo=UTC)
FIRST = BulkStep(
    100,
    START,
    START + timedelta(seconds=100),
    100,
    100,
    0,
    0,
    True,
    (300.0,) * 20,
    bulk_sent=100,
    bulk_deleted=100,
    redrives=0,
    dlq_messages=0,
    reconciler_throttles=0,
    feed_appends=100,
    feed_conflicts=0,
    receptions_per_second=1,
    configured_rate=1,
)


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


def _step(rows: int, offset: int) -> BulkStep:
    return replace(
        FIRST,
        rows=rows,
        authorized=rows,
        receipts=rows,
        bulk_sent=rows,
        bulk_deleted=rows,
        feed_appends=rows,
        started=START + timedelta(hours=offset),
        finished=START + timedelta(hours=offset + 1),
    )


MIDDLE = _step(500, 1)
LARGE = _step(1000, 2)


@pytest.mark.parametrize(
    ("allowed", "blocked"),
    [
        (replace(LARGE, bulk_sent=1249), replace(LARGE, bulk_sent=1251)),
        (replace(LARGE, redrives=49), replace(LARGE, redrives=51)),
        (replace(LARGE, receptions_per_second=0.801), replace(LARGE, receptions_per_second=0.799)),
        (LARGE, replace(LARGE, dlq_messages=1)),
        (LARGE, replace(LARGE, reconciler_throttles=1)),
        (replace(LARGE, feed_conflicts=299), replace(LARGE, feed_conflicts=301)),
    ],
    ids=["amplification", "redrives", "efficiency", "dlq", "throttles", "feed"],
)
def test_bulk_ladder_pressure_limits(allowed: BulkStep, blocked: BulkStep) -> None:
    assert next_level((FIRST, MIDDLE, allowed)) == 5000
    with pytest.raises(ValueError):
        next_level((FIRST, MIDDLE, blocked))


def test_bulk_ladder_accepts_exact_limits_and_small_sample_exemptions() -> None:
    small = replace(MIDDLE, redrives=40, receptions_per_second=0.5)
    boundary = replace(
        LARGE, bulk_sent=1250, redrives=50, receptions_per_second=0.8, feed_conflicts=300
    )
    assert next_level((FIRST, small, boundary)) == 5000
