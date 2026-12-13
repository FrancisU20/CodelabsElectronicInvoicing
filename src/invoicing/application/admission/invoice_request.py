from dataclasses import dataclass

from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue, normalize_payload
from invoicing.domain.hashing.payload_hash import payload_hash
from invoicing.domain.invoice.delivery_recipient import delivery_recipient
from invoicing.domain.invoice.invoice_body import InvoiceBody
from invoicing.domain.invoice.invoice_payload import canonicalize_invoice

INVOICE_DOCUMENT_TYPE = "01"


@dataclass(frozen=True, slots=True)
class InvoiceRequest:
    scope: AdmissionScope
    admission_key: str
    external_id: str
    digest: str
    payload: dict[str, JsonValue]
    number: InvoiceNumber

    @classmethod
    def from_payload(
        cls, scope: AdmissionScope, idempotency_key: str, payload: dict[str, PayloadValue]
    ) -> "InvoiceRequest":
        canonical = canonicalize_invoice(payload)
        normalized = normalize_payload(canonical)
        if (
            not isinstance(normalized, dict)
            or normalized.get("documentType") != INVOICE_DOCUMENT_TYPE
        ):
            raise ValueError("Expected an invoice payload")
        external_id = normalized.get("externalId")
        if not isinstance(external_id, str) or not external_id:
            raise ValueError("External ID is required")
        InvoiceBody.read(normalized)
        delivery_recipient(normalized)
        number = InvoiceNumber.read(scope, normalized, INVOICE_DOCUMENT_TYPE)
        canonical["fechaEmision"] = number.issue_date
        normalized["fechaEmision"] = number.issue_date.isoformat()
        key = AdmissionKey(
            scope.environment, scope.issuer_id, scope.client_id, INVOICE_OPERATION, idempotency_key
        )
        return cls(
            scope,
            key.encode(),
            external_id,
            payload_hash(INVOICE_OPERATION, scope.environment, scope.issuer_id, canonical),
            normalized,
            number,
        )
