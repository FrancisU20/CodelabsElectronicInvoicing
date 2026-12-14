from itertools import groupby

from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.invoice.invoice_body import InvoiceBody

VAT = "2"
CENTS_PER_UNIT = 100
INVOICE_VAT_BASE = "invoiceVatBaseCents#"
RESERVED_VAT_BASE = "reservedVatBaseCents#"
NOTE_VAT_BASE = "noteVatBaseCents#"
VAT_BASES_RECORDED = "vatBasesRecorded"


def vat_base_cents(payload: dict[str, JsonValue], family: DocumentFamily) -> dict[str, int]:
    body = InvoiceBody.read(payload, family)
    bases = sorted(
        (f"{tax.percentage_code}#{tax.rate.normalize():f}", int(line.base * CENTS_PER_UNIT))
        for line in body.lines
        for tax in line.taxes
        if tax.code == VAT
    )
    return {
        tariff: sum(base for _, base in rows)
        for tariff, rows in groupby(bases, key=lambda row: row[0])
    }
