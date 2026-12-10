from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as strategies

from invoicing.domain.access_key import AccessKey

pytestmark = pytest.mark.arch("§2.2")


@given(
    issued=strategies.dates(),
    sequential=strategies.integers(min_value=1, max_value=999_999_999),
    numeric_code=strategies.integers(min_value=0, max_value=99_999_999),
)
def test_access_key_encode_produces_49_digits_with_modulo_11(
    issued: date, sequential: int, numeric_code: int
) -> None:
    access_key = AccessKey(
        issue_date=issued,
        document_type="01",
        issuer_tax_id="0000000000001",
        fiscal_environment="1",
        establishment="002",
        emission_point="003",
        sequential=f"{sequential:09d}",
        numeric_code=f"{numeric_code:08d}",
        emission_type="1",
    ).encode()

    expected_body = (
        f"{issued.day:02d}{issued.month:02d}{issued.year:04d}"
        f"0100000000000011002003{sequential:09d}{numeric_code:08d}1"
    )
    total = sum(
        int(digit) * (2 + (47 - position) % 6) for position, digit in enumerate(expected_body)
    )
    remainder = (-total) % 11
    assert access_key == expected_body + str(1 if remainder == 10 else remainder)
    assert len(access_key) == 49


@pytest.mark.parametrize(
    ("sequential", "issuer_tax_id"),
    [
        ("12345678", "0000000000001"),
        ("0000000١٢", "0000000000001"),
        ("000000001", "179001234500"),
    ],
)
def test_access_key_invalid_component_rejects_input(sequential: str, issuer_tax_id: str) -> None:
    key = AccessKey(
        issue_date=date(2026, 12, 9),
        document_type="01",
        issuer_tax_id=issuer_tax_id,
        fiscal_environment="1",
        establishment="002",
        emission_point="003",
        sequential=sequential,
        numeric_code="12345678",
        emission_type="1",
    )

    with pytest.raises(ValueError):
        key.encode()
