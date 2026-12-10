import re
from decimal import ROUND_HALF_UP, Decimal

from invoicing.domain.hashing.canonical_json import JsonValue

CENT = Decimal("0.01")


def amount(value: JsonValue, digits: int = 14) -> Decimal:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,6})?", value):
        raise ValueError("Expected a nonnegative decimal string")
    parsed = Decimal(value)
    if len(parsed.normalize().as_tuple().digits) > digits or parsed.adjusted() >= digits:
        raise ValueError("Invoice decimal exceeds the digit limit")
    return parsed


def currency(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def optional_text(value: JsonValue, limit: int) -> str | None:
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
