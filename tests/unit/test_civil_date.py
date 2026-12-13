from datetime import UTC, date, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as strategies

from invoicing.domain.civil_date import EstablishmentZone, civil_date

pytestmark = pytest.mark.arch("§2.2")


@given(second=strategies.integers(min_value=0, max_value=59))
def test_civil_date_at_galapagos_midnight_uses_establishment_zone(second: int) -> None:
    instant = datetime(2026, 12, 9, 6, 0, second, tzinfo=UTC)
    previous_minute = instant - timedelta(minutes=1)

    assert (
        civil_date(previous_minute, EstablishmentZone.GALAPAGOS),
        civil_date(instant, EstablishmentZone.GALAPAGOS),
        civil_date(previous_minute, EstablishmentZone.GUAYAQUIL),
    ) == (date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 9))


def test_civil_date_naive_instant_rejects_input() -> None:
    with pytest.raises(ValueError):
        civil_date(datetime(2026, 12, 9, 0, 0), EstablishmentZone.GALAPAGOS)
