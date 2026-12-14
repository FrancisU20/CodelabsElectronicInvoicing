from invoicing.application.admission.credit_note_limit import (
    RESERVED_CREDIT_CENTS,
    RESERVED_DEBIT_CENTS,
)
from invoicing.application.admission.credit_tax_bases import (
    INVOICE_VAT_BASE,
    RESERVED_VAT_BASE,
    VAT_BASES_RECORDED,
    vat_base_cents,
)
from invoicing.application.admission.modified_document_reference import (
    BUYER_IDENTITY_FIELDS,
    BUYER_NAME_HASH,
    INVOICE_TOTAL,
    buyer_hash,
)
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.state.state_value import StateValue


def credit_invoice_snapshot(payload: dict[str, JsonValue]) -> dict[str, StateValue]:
    if payload.get("documentType") != DocumentFamily.INVOICE:
        return {}
    bases = vat_base_cents(payload, DocumentFamily.INVOICE)
    return {
        VAT_BASES_RECORDED: True,
        RESERVED_CREDIT_CENTS: 0,
        RESERVED_DEBIT_CENTS: 0,
        BUYER_NAME_HASH: buyer_hash(payload),
        **{f"{INVOICE_VAT_BASE}{tariff}": base for tariff, base in bases.items()},
        **{f"{RESERVED_VAT_BASE}{tariff}": 0 for tariff in bases},
        **{
            field: value
            for field in (*BUYER_IDENTITY_FIELDS, INVOICE_TOTAL)
            if isinstance(value := payload.get(field), str)
        },
    }
