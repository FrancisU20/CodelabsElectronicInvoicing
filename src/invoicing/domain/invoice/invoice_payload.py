from collections.abc import Callable

from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import PayloadValue
from invoicing.domain.hashing.scaled_decimal import ScaledDecimal

CURRENCY_SCALE = 2
QUANTITY_SCALE = 6
PRICE_SCALE = 6
RATE_SCALE = 2


def canonicalize_invoice(
    payload: dict[str, PayloadValue], family: DocumentFamily = DocumentFamily.INVOICE
) -> dict[str, PayloadValue]:
    if family is DocumentFamily.CREDIT_NOTE and "pagos" in payload:
        raise ValueError("A credit note does not contain payments")
    canonical = {
        **payload,
        "total": decimal_field(payload.get("total"), CURRENCY_SCALE),
        "detalles": payload_entries(payload.get("detalles"), _line),
    }
    if family in (DocumentFamily.INVOICE, DocumentFamily.PURCHASE_SETTLEMENT):
        canonical["pagos"] = payload_entries(payload.get("pagos"), _payment)
    return canonical


def payload_entries(
    value: PayloadValue, normalize: "Callable[[dict[str, PayloadValue]], PayloadValue]"
) -> list[PayloadValue]:
    if not isinstance(value, list) or not value:
        raise ValueError("Expected invoice items")
    return [normalize(_object(entry)) for entry in value]


def _object(value: PayloadValue) -> dict[str, PayloadValue]:
    if not isinstance(value, dict):
        raise ValueError("Expected invoice object")
    return value


def _line(line: dict[str, PayloadValue]) -> PayloadValue:
    return {
        **line,
        "cantidad": decimal_field(line.get("cantidad"), QUANTITY_SCALE),
        "precioUnitario": decimal_field(line.get("precioUnitario"), PRICE_SCALE),
        "descuento": decimal_field(line.get("descuento"), CURRENCY_SCALE),
        "impuestos": payload_entries(line.get("impuestos"), _tax),
    }


def _tax(tax: dict[str, PayloadValue]) -> PayloadValue:
    return {**tax, "tarifa": decimal_field(tax.get("tarifa"), RATE_SCALE)}


def _payment(payment: dict[str, PayloadValue]) -> PayloadValue:
    return {**payment, "total": decimal_field(payment.get("total"), CURRENCY_SCALE)}


def decimal_field(value: PayloadValue, scale: int) -> ScaledDecimal:
    if isinstance(value, ScaledDecimal):
        value = value.canonical_text()
    if not isinstance(value, str):
        raise ValueError("Expected an invoice decimal string")
    return ScaledDecimal(value, scale)
