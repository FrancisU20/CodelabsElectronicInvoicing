from datetime import date
from hashlib import sha256

import pytest
from hypothesis import given
from hypothesis import strategies as strategies

from invoicing.domain.hashing.canonical_json import PayloadValue
from invoicing.domain.hashing.payload_hash import payload_hash
from invoicing.domain.hashing.scaled_decimal import ScaledDecimal

pytestmark = pytest.mark.arch("Anexo 01 §A1")


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({"amount": ScaledDecimal("12.5", 2)}, {"amount": ScaledDecimal("12.50", 2)}),
        ({"amount": ScaledDecimal("-0", 2)}, {"amount": ScaledDecimal("0.00", 2)}),
        ({"memo": None}, {}),
        ({"name": "Cafe\u0301"}, {"name": "Café"}),
    ],
)
def test_payload_hash_equivalent_validated_values_match(
    first: PayloadValue, second: PayloadValue
) -> None:
    assert payload_hash("invoice", "1", "issuer", first) == payload_hash(
        "invoice", "1", "issuer", second
    )


def test_payload_hash_item_order_changes_digest() -> None:
    assert payload_hash("invoice", "1", "issuer", {"items": ["first", "second"]}) != payload_hash(
        "invoice", "1", "issuer", {"items": ["second", "first"]}
    )


def test_payload_hash_normalized_envelope_matches_canonical_bytes() -> None:
    canonical = (
        b'{"body":{"amount":"12.50","issued":"2026-12-09"},"fiscalEnvironment":"1",'
        b'"issuerId":"issuer","operation":"invoice","v":1}'
    )
    digest = payload_hash(
        "invoice", "1", "issuer", {"amount": ScaledDecimal("12.5", 2), "issued": date(2026, 12, 9)}
    )
    assert digest == "c14n-v1:" + sha256(canonical).hexdigest()


@given(
    values=strategies.dictionaries(
        strategies.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1),
        strategies.integers(),
        min_size=2,
    )
)
def test_payload_hash_reordered_object_keys_keep_digest(values: dict[str, int]) -> None:
    first: dict[str, PayloadValue] = dict(values)
    second: dict[str, PayloadValue] = dict(reversed(tuple(values.items())))
    assert payload_hash("invoice", "1", "issuer", first) == payload_hash(
        "invoice", "1", "issuer", second
    )


@pytest.mark.parametrize(
    "body",
    [
        {"amount": ScaledDecimal("12.500", 2)},
        {"amount": ScaledDecimal("1E+1", 2)},
        {"amount": ScaledDecimal("1_000.5", 2)},
        {"amount": ScaledDecimal("١٢.٥", 2)},
        {"amount": 12.5},
        {"name": " padded"},
        {"é": "non-ASCII key"},
    ],
)
def test_payload_hash_invalid_normalization_rejects_input(body: PayloadValue) -> None:
    with pytest.raises(ValueError):
        payload_hash("invoice", "1", "issuer", body)
