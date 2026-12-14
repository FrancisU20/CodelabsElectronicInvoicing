from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.domain.hashing.scaled_decimal import ScaledDecimal
from invoicing.domain.invoice.invoice_payload import CURRENCY_SCALE

DECIMALS = frozenset(
    {
        "totalSinImpuestos",
        "importeTotal",
        "baseImponible",
        "tarifa",
        "valorImpuesto",
        "porcentajeRetener",
        "valorRetenido",
        "total",
    }
)


def rows(value: JsonValue) -> list[dict[str, JsonValue]]:
    if not isinstance(value, list) or not value:
        raise ValueError("Expected withholding rows")
    return [_row(element) for element in value]


def _row(value: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise ValueError("Expected a withholding object")
    return value


def canonicalize_withholding(value: dict[str, PayloadValue]) -> dict[str, PayloadValue]:
    return {
        field: _decimal(entry) if field in DECIMALS else _nested(entry)
        for field, entry in value.items()
    }


def _nested(value: PayloadValue) -> PayloadValue:
    if isinstance(value, list):
        return [_nested(entry) for entry in value]
    if isinstance(value, dict):
        return canonicalize_withholding(value)
    return value


def _decimal(value: PayloadValue) -> ScaledDecimal:
    if not isinstance(value, str):
        raise ValueError("Expected a withholding decimal string")
    return ScaledDecimal(value, CURRENCY_SCALE)
