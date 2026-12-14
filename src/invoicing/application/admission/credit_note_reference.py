from dataclasses import replace
from datetime import date

from invoicing.application.admission.admission_error import (
    MODIFIED_DOCUMENT_BUYER_MISMATCH,
    MODIFIED_DOCUMENT_NOT_AUTHORIZED,
    MODIFIED_DOCUMENT_NOT_CREDITABLE,
    MODIFIED_DOCUMENT_NOT_FOUND,
    MODIFIED_DOCUMENT_TAX_RATE_MISMATCH,
    MODIFIED_DOCUMENT_VALUE_EXCEEDED,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.credit_note_limit import (
    RESERVED_CREDIT_CENTS,
    CreditNoteLimit,
)
from invoicing.application.admission.credit_tax_bases import (
    CENTS_PER_UNIT,
    INVOICE_VAT_BASE,
    RESERVED_VAT_BASE,
    VAT_BASES_RECORDED,
    vat_base_cents,
)
from invoicing.application.admission.family_gate import CREDIT_NOTE_ENABLED as CREDIT_NOTE_ENABLED
from invoicing.application.admission.family_gate import require_family_enabled
from invoicing.application.admission.invoice_request import (
    MODIFIED_DATE,
    MODIFIED_DOCUMENT_ID,
    MODIFIED_NUMBER,
    InvoiceRequest,
)
from invoicing.application.document_actions.cancellation_state import (
    MODIFIED_DOCUMENT_CANCELLATION_PENDING,
    blocks_credit,
)
from invoicing.application.signing.issuer_profile import load_issuer_profile
from invoicing.domain.access_key import AccessKey
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.invoice.invoice_amount import amount
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_store import StateStore

BUYER_IDENTITY_FIELDS = ("tipoIdentificacionComprador", "identificacionComprador")
INVOICE_TOTAL = "total"
FINAL_CONSUMER = "07"
FINAL_CONSUMER_RESTRICTION_START = date(2026, 1, 1)


def prepare_credit_note(
    store: StateStore, request: InvoiceRequest
) -> tuple[InvoiceRequest, CreditNoteLimit]:
    profile = load_issuer_profile(store, request.scope.target)
    require_family_enabled(profile, DocumentFamily.CREDIT_NOTE)
    source = _authorized_source(store, request)
    source_key = _source_identity(request, source.attributes.get("accessKey"))
    limit = _source_limit(request.payload, source, source_key.issue_date)
    number = f"{source_key.establishment}-{source_key.emission_point}-{source_key.sequential}"
    return replace(
        request,
        payload={
            **request.payload,
            MODIFIED_NUMBER: number,
            MODIFIED_DATE: source_key.issue_date.strftime("%d/%m/%Y"),
        },
    ), limit


def credit_note_limit(store: StateStore, request: InvoiceRequest) -> CreditNoteLimit:
    source = _authorized_source(store, request)
    source_key = _source_identity(request, source.attributes.get("accessKey"))
    return _source_limit(request.payload, source, source_key.issue_date)


def _authorized_source(store: StateStore, request: InvoiceRequest) -> StateItem:
    identifier = request.payload.get(MODIFIED_DOCUMENT_ID)
    if not isinstance(identifier, str):
        raise AdmissionError(MODIFIED_DOCUMENT_NOT_FOUND)
    source = store.get_strong(document_header_key(identifier))
    if source is None or (
        source.attributes.get("issuerId") != request.scope.issuer_id
        or source.attributes.get("fiscalEnvironment") != request.scope.environment
    ):
        raise AdmissionError(MODIFIED_DOCUMENT_NOT_FOUND)
    if source.attributes.get("fiscalStatus") != FiscalStatus.AUTHORIZED:
        raise AdmissionError(MODIFIED_DOCUMENT_NOT_AUTHORIZED)
    if blocks_credit(source.attributes):
        raise AdmissionError(MODIFIED_DOCUMENT_CANCELLATION_PENDING)
    return source


def _source_limit(
    credit_note: dict[str, JsonValue], source: StateItem, issue_date: date
) -> CreditNoteLimit:
    original = source.attributes
    if any(not isinstance(original.get(field), str) for field in BUYER_IDENTITY_FIELDS):
        raise AdmissionError(UNAVAILABLE)
    if (
        original.get(BUYER_IDENTITY_FIELDS[0]) == FINAL_CONSUMER
        and issue_date >= FINAL_CONSUMER_RESTRICTION_START
    ):
        raise AdmissionError(MODIFIED_DOCUMENT_NOT_CREDITABLE)
    if any(credit_note.get(field) != original.get(field) for field in BUYER_IDENTITY_FIELDS):
        raise AdmissionError(MODIFIED_DOCUMENT_BUYER_MISMATCH)
    total = original.get(INVOICE_TOTAL)
    try:
        original_total = amount(total if isinstance(total, str) else None)
    except ValueError:
        raise AdmissionError(UNAVAILABLE) from None
    note_total = amount(credit_note.get(INVOICE_TOTAL))
    if note_total > original_total:
        raise AdmissionError(MODIFIED_DOCUMENT_VALUE_EXCEEDED)
    ceilings, amounts = _vat_limits(credit_note, source)
    return CreditNoteLimit(
        source,
        {RESERVED_CREDIT_CENTS: int(original_total * CENTS_PER_UNIT), **ceilings},
        {RESERVED_CREDIT_CENTS: int(note_total * CENTS_PER_UNIT), **amounts},
    )


def _vat_limits(
    credit_note: dict[str, JsonValue], source: StateItem
) -> tuple[dict[str, int], dict[str, int]]:
    if source.attributes.get(VAT_BASES_RECORDED) is not True:
        raise AdmissionError(UNAVAILABLE)
    bases = vat_base_cents(credit_note, DocumentFamily.CREDIT_NOTE)
    return (
        {f"{RESERVED_VAT_BASE}{tariff}": _original_base(source, tariff) for tariff in bases},
        {f"{RESERVED_VAT_BASE}{tariff}": base for tariff, base in bases.items()},
    )


def _original_base(source: StateItem, tariff: str) -> int:
    base = source.attributes.get(f"{INVOICE_VAT_BASE}{tariff}")
    if type(base) is not int or base < 0:
        raise AdmissionError(MODIFIED_DOCUMENT_TAX_RATE_MISMATCH)
    return base


def _source_identity(request: InvoiceRequest, access_key: object) -> AccessKey:
    try:
        if not isinstance(access_key, str):
            raise ValueError("Missing fiscal identity")
        source_key = AccessKey.decode(access_key)
    except ValueError:
        raise AdmissionError(UNAVAILABLE) from None
    if (
        source_key.document_type != DocumentFamily.INVOICE
        or source_key.issuer_tax_id != request.scope.issuer_ruc
        or source_key.fiscal_environment != request.scope.environment.sri_code
    ):
        raise AdmissionError(MODIFIED_DOCUMENT_NOT_FOUND)
    return source_key
