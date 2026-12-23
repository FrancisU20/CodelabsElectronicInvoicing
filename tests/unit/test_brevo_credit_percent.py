from datetime import UTC, datetime, timedelta

import pytest

from invoicing.application.delivery.brevo_credit_ledger import (
    BALANCE_FRESHNESS,
    BREVO_CREDITS,
    RECONCILED_AT,
    credit_percent,
)
from invoicing.application.due_index import epoch_ms
from invoicing.ports.state.state_item import StateItem

pytestmark = pytest.mark.arch("§10.2 §11")
NOW = datetime(2026, 12, 23, tzinfo=UTC)


@pytest.mark.parametrize(
    ("age", "percent"), [(timedelta(hours=1), 50.0), (BALANCE_FRESHNESS * 2, None)]
)
def test_only_a_recent_balance_counts_as_available(age: timedelta, percent: float | None) -> None:
    row = StateItem(BREVO_CREDITS, {"remaining": 150, RECONCILED_AT: epoch_ms(NOW - age)})
    assert credit_percent(row, 300, NOW) == percent


def test_missing_balance_is_not_reported() -> None:
    assert credit_percent(None, 300, NOW) is None
