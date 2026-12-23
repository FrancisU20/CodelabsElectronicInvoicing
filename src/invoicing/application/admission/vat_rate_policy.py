from decimal import Decimal
from typing import Final

from invoicing.application.admission.admission_error import VAT_RATE_MISMATCH, AdmissionError
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.invoice.invoice_amount import amount
from invoicing.domain.invoice.invoice_tax import RATE_DIGITS, VAT
from invoicing.domain.payload_rows import rows

FIXED_VAT_RATES: Final = {
    "0": Decimal(0),
    "2": Decimal(12),
    "3": Decimal(14),
    "4": Decimal(15),
    "5": Decimal(5),
    "6": Decimal(0),
    "7": Decimal(0),
    "10": Decimal(13),
}
SUPPORT_TAX_CODE = "codImpuestoDocSustento"


def require_vat_rates(payload: dict[str, JsonValue], family: DocumentFamily) -> None:
    if any(map(_mismatched, _taxes(payload, family))):
        raise AdmissionError(VAT_RATE_MISMATCH)


def _taxes(payload: dict[str, JsonValue], family: DocumentFamily) -> list[dict[str, JsonValue]]:
    match family:
        case DocumentFamily.REMISSION_GUIDE:
            return []
        case DocumentFamily.DEBIT_NOTE:
            return rows(payload.get("impuestos"))
        case DocumentFamily.WITHHOLDING:
            return _nested(payload, "docsSustento", "impuestosDocSustento")
        case _:
            return _nested(payload, "detalles", "impuestos")


def _nested(payload: dict[str, JsonValue], parent: str, field: str) -> list[dict[str, JsonValue]]:
    return [tax for entry in rows(payload.get(parent)) for tax in rows(entry.get(field))]


def _mismatched(tax: dict[str, JsonValue]) -> bool:
    expected = FIXED_VAT_RATES.get(str(tax.get("codigoPorcentaje")))
    return (
        tax.get("codigo", tax.get(SUPPORT_TAX_CODE)) == VAT
        and expected is not None
        and amount(tax.get("tarifa"), RATE_DIGITS) != expected
    )
