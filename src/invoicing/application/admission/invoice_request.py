import re
from dataclasses import dataclass

from invoicing.application.admission.admission_records import business_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.correction_identity import (
    CORRECTION_OPERATION,
    CorrectionIdentity,
)
from invoicing.application.admission.purchase_settlement_policy import validate_settlement
from invoicing.application.admission.remission_policy import (
    canonicalize_guide,
    validate_transport_dates,
)
from invoicing.application.admission.withholding_policy import (
    require_domestic_invoice_support,
    validate_withholding,
)
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.batch_row import CANONICAL_ULID, ROW_IDENTIFIER
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue, normalize_payload
from invoicing.domain.hashing.payload_hash import payload_hash
from invoicing.domain.invoice.debit_note import canonicalize_debit, validate_debit
from invoicing.domain.invoice.delivery_recipient import delivery_recipient
from invoicing.domain.invoice.invoice_amount import optional_text
from invoicing.domain.invoice.invoice_body import InvoiceBody
from invoicing.domain.invoice.invoice_payload import canonicalize_invoice
from invoicing.domain.withholding.withholding_payload import canonicalize_withholding
from invoicing.ports.state.state_key import StateKey

REMISSION_GUIDE_OPERATION = "REMISSION_GUIDE"
CREDIT_NOTE_OPERATION = "CREDIT_NOTE"
DEBIT_NOTE_OPERATION = "DEBIT_NOTE"
PURCHASE_SETTLEMENT_OPERATION = "PURCHASE_SETTLEMENT"
WITHHOLDING_OPERATION = "WITHHOLDING"
OPERATIONS = {
    DocumentFamily.INVOICE: INVOICE_OPERATION,
    DocumentFamily.CREDIT_NOTE: CREDIT_NOTE_OPERATION,
    DocumentFamily.DEBIT_NOTE: DEBIT_NOTE_OPERATION,
    DocumentFamily.PURCHASE_SETTLEMENT: PURCHASE_SETTLEMENT_OPERATION,
    DocumentFamily.WITHHOLDING: WITHHOLDING_OPERATION,
    DocumentFamily.REMISSION_GUIDE: REMISSION_GUIDE_OPERATION,
}
MODIFIED_DOCUMENT_ID = "modifiedDocumentId"
MODIFIED_NUMBER = "numDocModificado"
MODIFIED_DATE = "fechaEmisionDocSustento"
CREDIT_NOTE_REASON = "motivo"
DOCUMENT_IDENTIFIER = re.compile(f"{CANONICAL_ULID.pattern}|{ROW_IDENTIFIER.pattern}")


@dataclass(frozen=True, slots=True)
class InvoiceRequest:
    scope: AdmissionScope
    admission_key: str
    external_id: str
    digest: str
    payload: dict[str, JsonValue]
    number: InvoiceNumber
    correction: CorrectionIdentity | None = None

    @property
    def family(self) -> DocumentFamily:
        return DocumentFamily(self.number.series.document_type)

    @property
    def operation(self) -> str:
        return CORRECTION_OPERATION if self.correction is not None else OPERATIONS[self.family]

    @property
    def business_reference(self) -> str:
        return self.external_id if self.correction is None else self.correction.reference

    @property
    def reservation_key(self) -> StateKey:
        if self.correction is not None:
            return self.correction.reservation_key
        return business_key(self.scope.target, self.external_id)

    @classmethod
    def from_payload(
        cls,
        scope: AdmissionScope,
        idempotency_key: str,
        payload: dict[str, PayloadValue],
        family: DocumentFamily = DocumentFamily.INVOICE,
    ) -> "InvoiceRequest":
        canonical = canonicalize_document(payload, family)
        normalized, external_id = validate_document_shape(normalize_payload(canonical), family)
        number = InvoiceNumber.read(scope, normalized, family)
        canonical["fechaEmision"] = number.issue_date
        normalized["fechaEmision"] = number.issue_date.isoformat()
        if family is DocumentFamily.WITHHOLDING:
            validate_withholding(normalized, number.issue_date)
        if family is DocumentFamily.REMISSION_GUIDE:
            validate_transport_dates(normalized, number.issue_date)
        operation = OPERATIONS[family]
        key = AdmissionKey(
            scope.environment, scope.issuer_id, scope.client_id, operation, idempotency_key
        )
        return cls(
            scope,
            key.encode(),
            external_id,
            payload_hash(operation, scope.environment, scope.issuer_id, canonical),
            normalized,
            number,
        )


def validate_document_shape(
    payload: JsonValue, family: DocumentFamily, *, defer_policy: bool = False
) -> tuple[dict[str, JsonValue], str]:
    if not isinstance(payload, dict) or payload.get("documentType") != family:
        raise ValueError("Document type does not match the admission route")
    external_id = payload.get("externalId")
    if not isinstance(external_id, str) or not external_id:
        raise ValueError("External ID is required")
    if not defer_policy and family in (
        DocumentFamily.INVOICE,
        DocumentFamily.PURCHASE_SETTLEMENT,
        DocumentFamily.CREDIT_NOTE,
    ):
        InvoiceBody.read(payload, family)
    delivery_recipient(payload)
    if family in (DocumentFamily.CREDIT_NOTE, DocumentFamily.DEBIT_NOTE):
        _validate_note(payload, family, defer_policy=defer_policy)
    return payload, external_id


def _validate_note(
    payload: dict[str, JsonValue], family: DocumentFamily, *, defer_policy: bool
) -> None:
    identifier = payload.get(MODIFIED_DOCUMENT_ID)
    if family is DocumentFamily.DEBIT_NOTE:
        if not defer_policy:
            validate_debit(payload)
    elif not optional_text(payload.get(CREDIT_NOTE_REASON), 300):
        raise ValueError("Missing credit note reason")
    if (
        not isinstance(identifier, str)
        or not DOCUMENT_IDENTIFIER.fullmatch(identifier)
        or any(field in payload for field in (MODIFIED_NUMBER, MODIFIED_DATE, "codDocModificado"))
    ):
        raise ValueError("Invalid modified document or reason")


def canonicalize_document(
    payload: dict[str, PayloadValue], family: DocumentFamily, *, defer_policy: bool = False
) -> dict[str, PayloadValue]:
    if family is DocumentFamily.WITHHOLDING:
        if not defer_policy:
            require_domestic_invoice_support(payload)
        return canonicalize_withholding(payload)
    if family is DocumentFamily.REMISSION_GUIDE:
        return canonicalize_guide(payload, defer_policy=defer_policy)
    if family is DocumentFamily.DEBIT_NOTE:
        return canonicalize_debit(payload)
    if family is DocumentFamily.PURCHASE_SETTLEMENT and not defer_policy:
        validate_settlement(payload)
    return canonicalize_invoice(payload, family)
