from dataclasses import replace

from invoicing.application.admission.admission_error import (
    CREDIT_NOTE_DISABLED,
    MODIFIED_DOCUMENT_NOT_AUTHORIZED,
    MODIFIED_DOCUMENT_NOT_FOUND,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.invoice_request import (
    MODIFIED_DATE,
    MODIFIED_DOCUMENT_ID,
    MODIFIED_NUMBER,
    InvoiceRequest,
)
from invoicing.application.signing.issuer_profile import load_issuer_profile
from invoicing.domain.access_key import AccessKey
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_store import StateStore

CREDIT_NOTE_ENABLED = "creditNoteEnabled"


def prepare_credit_note(store: StateStore, request: InvoiceRequest) -> InvoiceRequest:
    profile = load_issuer_profile(store, request.scope.target)
    if profile is None or profile.attributes.get(CREDIT_NOTE_ENABLED) is not True:
        raise AdmissionError(CREDIT_NOTE_DISABLED)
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
    source_key = _source_identity(request, source.attributes.get("accessKey"))
    number = f"{source_key.establishment}-{source_key.emission_point}-{source_key.sequential}"
    return replace(
        request,
        payload={
            **request.payload,
            MODIFIED_NUMBER: number,
            MODIFIED_DATE: source_key.issue_date.strftime("%d/%m/%Y"),
        },
    )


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
