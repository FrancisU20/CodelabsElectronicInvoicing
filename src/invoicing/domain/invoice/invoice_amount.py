import re
from decimal import ROUND_HALF_UP, Decimal

from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue

CENT = Decimal("0.01")
CURRENCY_DIGITS = 14


def amount(value: JsonValue, digits: int = CURRENCY_DIGITS) -> Decimal:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,6})?", value):
        raise ValueError("Expected a nonnegative decimal string")
    return _bounded(Decimal(value), digits)


def currency(value: Decimal) -> Decimal:
    if value.adjusted() >= CURRENCY_DIGITS:
        raise ValueError("Invoice amount exceeds the currency limit")
    return _bounded(value.quantize(CENT, rounding=ROUND_HALF_UP), CURRENCY_DIGITS)


def _bounded(value: Decimal, digits: int) -> Decimal:
    if len(value.normalize().as_tuple().digits) > digits or value.adjusted() >= digits:
        raise ValueError("Invoice decimal exceeds the digit limit")
    return value


def optional_text(value: JsonValue | PayloadValue, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value or len(value) > limit or not value.isprintable():
        raise ValueError("Invalid optional invoice text")
    return value


def required_text(value: str, limit: int) -> str:
    text = optional_text(value, limit)
    if text is None:
        raise ValueError("Missing invoice text")
    return text
