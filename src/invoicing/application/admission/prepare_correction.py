import re
from dataclasses import replace
from datetime import datetime
from decimal import Decimal

from invoicing.application.admission.admission_error import (
    CORRECTION_NOT_ENABLED,
    DOCUMENT_NOT_CORRECTABLE,
    NOT_FOUND,
    REVISION_CONFLICT,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.correction_identity import (
    CORRECTION_ENABLED,
    CORRECTION_OPERATION,
    CORRECTION_OWNER,
    CorrectionIdentity,
)
from invoicing.application.admission.credit_note_limit import DEBIT_NOTE_CENTS
from invoicing.application.admission.credit_tax_bases import CENTS_PER_UNIT
from invoicing.application.admission.invoice_request import (
    DOCUMENT_IDENTIFIER,
    MODIFIED_DATE,
    MODIFIED_DOCUMENT_ID,
    MODIFIED_NUMBER,
    InvoiceRequest,
)
from invoicing.application.admission.source_payload import SourcePayload
from invoicing.application.dispatch.fiscal_rejection import (
    CORRECTION_CLASS,
    ELECTRONIC_AGREEMENT_REQUIRED,
)
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.application.signing.issuer_profile import load_issuer_profile
from invoicing.domain.access_key import AccessKey
from invoicing.domain.dispatch.correction_class import CorrectionClass
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.domain.hashing.payload_hash import payload_hash
from invoicing.domain.invoice.invoice_amount import amount
from invoicing.domain.invoice.invoice_body import InvoiceBody
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_store import StateStore

CORRECTABLE_STATES = frozenset({FiscalStatus.RETURNED, FiscalStatus.NOT_AUTHORIZED})
CORRECTION_REFERENCE = re.compile(r"[A-Za-z0-9._-]{1,128}")


def correction_request(
    scope: AdmissionScope, identifier: str, transport_key: str, payload: PayloadValue
) -> InvoiceRequest:
    match payload:
        case {
            "correctionId": str(reference),
            "baseRevision": int(revision),
            "document": dict(content),
        } if (
            type(revision) is int
            and revision > 0
            and CORRECTION_REFERENCE.fullmatch(reference)
            and DOCUMENT_IDENTIFIER.fullmatch(identifier)
        ):
            raw_family = content.get("documentType")
            family = (
                DocumentFamily(raw_family)
                if isinstance(raw_family, str)
                else DocumentFamily.INVOICE
            )
            request = InvoiceRequest.from_payload(scope, transport_key, content, family)
            identity = CorrectionIdentity(identifier, reference, revision)
            return replace(
                request,
                correction=identity,
                admission_key=AdmissionKey(
                    scope.environment,
                    scope.issuer_id,
                    scope.client_id,
                    CORRECTION_OPERATION,
                    transport_key,
                ).encode(),
                digest=correction_digest(request, identity),
            )
        case _:
            raise ValueError("Invalid correction")


def correction_digest(request: InvoiceRequest, identity: CorrectionIdentity) -> str:
    return payload_hash(
        CORRECTION_OPERATION,
        request.scope.environment,
        request.scope.issuer_id,
        [identity.document_id, identity.reference, identity.base_revision, request.digest],
    )


def correction_header(store: StateStore, request: InvoiceRequest) -> StateItem:
    correction = request.correction
    if correction is None:
        raise AdmissionError(UNAVAILABLE)
    header = store.get_strong(document_header_key(correction.document_id))
    if header is None or (
        header.attributes.get("issuerId") != request.scope.issuer_id
        or header.attributes.get("fiscalEnvironment") != request.scope.environment
    ):
        raise AdmissionError(NOT_FOUND)
    if (
        header.attributes.get("fiscalStatus") not in CORRECTABLE_STATES
        or CORRECTION_OWNER in header.attributes
        or header.attributes.get("closedWithoutCorrection") is True
    ):
        raise AdmissionError(DOCUMENT_NOT_CORRECTABLE)
    if header.attributes.get("revision") != correction.base_revision:
        raise AdmissionError(REVISION_CONFLICT)
    try:
        custody = CustodyPolicy.read(header.attributes)
    except ValueError:
        raise AdmissionError(UNAVAILABLE) from None
    if custody != request.scope.custody:
        raise AdmissionError(UNAVAILABLE)
    profile = load_issuer_profile(store, request.scope.target)
    if (
        profile is None
        or profile.attributes.get(CORRECTION_ENABLED) is not True
        or header.attributes.get(CORRECTION_CLASS) != CorrectionClass.CORRECTABLE
        or (
            header.attributes.get(ELECTRONIC_AGREEMENT_REQUIRED) == 1
            and profile.attributes.get("electronicMediaAgreementAccepted") is not True
        )
    ):
        raise AdmissionError(CORRECTION_NOT_ENABLED)
    return header


def prepare_correction(
    source: SourcePayload, request: InvoiceRequest, now: datetime
) -> InvoiceRequest:
    header = correction_header(source.store, request)
    original = source.read(request.scope.target, header, now)
    access_key = header.attributes.get("accessKey")
    if not isinstance(access_key, str):
        raise AdmissionError(UNAVAILABLE)
    try:
        identity = AccessKey.decode(access_key)
    except ValueError:
        raise AdmissionError(UNAVAILABLE) from None
    if (
        request.number.access_key(identity.numeric_code) != access_key
        or request.external_id != header.attributes.get("externalId")
        or request.payload.get("accessKey", access_key) != access_key
    ):
        raise AdmissionError(DOCUMENT_NOT_CORRECTABLE)
    if request.family is DocumentFamily.DEBIT_NOTE:
        invoice = header.attributes.get(MODIFIED_DOCUMENT_ID)
        cents = int(amount(request.payload["valorTotal"]) * CENTS_PER_UNIT)
        if request.payload[MODIFIED_DOCUMENT_ID] != invoice or cents != header.attributes.get(
            DEBIT_NOTE_CENTS
        ):
            raise AdmissionError(DOCUMENT_NOT_CORRECTABLE)
        return request
    if request.family != DocumentFamily.CREDIT_NOTE:
        return request
    return _correct_credit(request, original)


def _correct_credit(request: InvoiceRequest, original: dict[str, JsonValue]) -> InvoiceRequest:
    fields = (
        MODIFIED_DOCUMENT_ID,
        "total",
        "tipoIdentificacionComprador",
        "identificacionComprador",
    )
    if any(original.get(field) != request.payload.get(field) for field in fields) or not (
        _same_tax_bases(
            InvoiceBody.read(original, DocumentFamily.CREDIT_NOTE),
            InvoiceBody.read(request.payload, DocumentFamily.CREDIT_NOTE),
        )
    ):
        raise AdmissionError(DOCUMENT_NOT_CORRECTABLE)
    return replace(
        request,
        payload={
            **request.payload,
            MODIFIED_NUMBER: original.get(MODIFIED_NUMBER),
            MODIFIED_DATE: original.get(MODIFIED_DATE),
        },
    )


def _same_tax_bases(original: InvoiceBody, corrected: InvoiceBody) -> bool:
    if original.taxes != corrected.taxes:
        return False
    return _rates(original) == _rates(corrected)


def _rates(body: InvoiceBody) -> frozenset[tuple[str, str, Decimal]]:
    return frozenset(
        (tax.code, tax.percentage_code, tax.rate) for line in body.lines for tax in line.taxes
    )
