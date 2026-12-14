from decimal import Decimal
from functools import partial

from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.domain.invoice.invoice_amount import amount, optional_text
from invoicing.domain.invoice.invoice_body import ZERO
from invoicing.domain.invoice.invoice_payload import (
    CURRENCY_SCALE,
    RATE_SCALE,
    decimal_field,
    payload_entries,
)
from invoicing.domain.invoice.invoice_payment import InvoicePayment
from invoicing.domain.invoice.invoice_tax import VAT, InvoiceTax
from invoicing.domain.payload_rows import rows


def canonicalize_debit(payload: dict[str, PayloadValue]) -> dict[str, PayloadValue]:
    return {
        **_decimals(payload, fields=("totalSinImpuestos", "valorTotal")),
        "motivos": payload_entries(payload.get("motivos"), partial(_decimals, fields=("valor",))),
        "impuestos": payload_entries(
            payload.get("impuestos"),
            partial(_decimals, fields=("baseImponible", "valor", "tarifa")),
        ),
        "pagos": payload_entries(payload.get("pagos"), partial(_decimals, fields=("total",))),
    }


def _decimals(
    record: dict[str, PayloadValue], *, fields: tuple[str, ...]
) -> dict[str, PayloadValue]:
    return {
        **record,
        **{
            field: decimal_field(
                record.get(field), RATE_SCALE if field == "tarifa" else CURRENCY_SCALE
            )
            for field in fields
        },
    }


def validate_debit(payload: dict[str, JsonValue]) -> None:
    reasons = rows(payload["motivos"])
    taxes = rows(payload["impuestos"])
    subtotal = amount(payload["totalSinImpuestos"])
    total = amount(payload["valorTotal"])
    if (
        not total
        or any(not optional_text(reason.get("razon"), 300) for reason in reasons)
        or sum((amount(reason["valor"]) for reason in reasons), ZERO) != subtotal
        or sum((amount(tax["baseImponible"]) for tax in taxes), ZERO) != subtotal
        or subtotal + sum(map(_tax, taxes), ZERO) != total
        or sum(map(_payment, rows(payload["pagos"])), ZERO) != total
    ):
        raise ValueError("Invalid debit note amounts")


def _tax(entry: dict[str, JsonValue]) -> Decimal:
    tax = InvoiceTax.read(entry)
    value = amount(entry["valor"])
    if tax.code != VAT or tax.total(amount(entry["baseImponible"])) != value:
        raise ValueError("Invalid debit VAT")
    return value


def _payment(entry: dict[str, JsonValue]) -> Decimal:
    if ("plazo" in entry) != ("unidadTiempo" in entry):
        raise ValueError("Incomplete payment term")
    if "plazo" in entry:
        amount(entry["plazo"])
        if not optional_text(entry["unidadTiempo"], 10):
            raise ValueError("Missing payment unit")
    return InvoicePayment.read(entry).total
