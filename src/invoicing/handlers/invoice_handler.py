import json
from collections.abc import Callable, Mapping
from functools import partial
from urllib.parse import quote

from invoicing.application.admission.admission_error import (
    BULK_CAPACITY_EXCEEDED,
    CORRECTION_NOT_ENABLED,
    CREDIT_NOTE_DISABLED,
    DEBIT_NOTE_DISABLED,
    DEBIT_NOTE_FINAL_CONSUMER_NOT_SUPPORTED,
    DOCUMENT_NOT_CORRECTABLE,
    DOCUMENT_TOO_LARGE,
    IN_PROGRESS,
    INVALID_REQUEST,
    MODIFIED_DOCUMENT_BUYER_MISMATCH,
    MODIFIED_DOCUMENT_NOT_AUTHORIZED,
    MODIFIED_DOCUMENT_NOT_CREDITABLE,
    MODIFIED_DOCUMENT_NOT_DEBITABLE,
    MODIFIED_DOCUMENT_NOT_FOUND,
    MODIFIED_DOCUMENT_TAX_RATE_MISMATCH,
    MODIFIED_DOCUMENT_VALUE_EXCEEDED,
    NOT_CONFIRMED,
    NOT_FOUND,
    PURCHASE_SETTLEMENT_DISABLED,
    PURCHASE_SETTLEMENT_FOREIGN_SUPPLIER_NOT_SUPPORTED,
    PURCHASE_SETTLEMENT_REIMBURSEMENT_NOT_SUPPORTED,
    PURCHASE_SETTLEMENT_RUC_SUPPLIER_NOT_SUPPORTED,
    REMISSION_FOREIGN_CARRIER_NOT_SUPPORTED,
    REMISSION_GUIDE_DISABLED,
    REMISSION_MULTIPLE_RECIPIENTS_NOT_SUPPORTED,
    REMISSION_SUPPORT_NOT_SUPPORTED,
    REVISION_CONFLICT,
    SOURCE_PAYLOAD_EXPIRED,
    SOURCE_UNAVAILABLE,
    UNAVAILABLE,
    VAT_RATE_MISMATCH,
    WITHHOLDING_DISABLED,
    WITHHOLDING_FOREIGN_PAYMENT_NOT_SUPPORTED,
    WITHHOLDING_SUPPORT_NOT_SUPPORTED,
    AdmissionError,
)
from invoicing.application.admission.admission_outcome import AdmissionOutcome
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.batch_envelope import INLINE_MAX_BYTES
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.admission.prepare_correction import correction_request
from invoicing.application.document_actions.cancellation_state import (
    MODIFIED_DOCUMENT_CANCELLATION_PENDING,
)
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.signing.signing_error import SigningError
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue, json_object
from invoicing.handlers.http_json import json_response
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.m2m_route import (
    BATCHES,
    CREDIT_NOTE,
    DEBIT_NOTE,
    INVOICE,
    PURCHASE_SETTLEMENT,
    WAYBILL,
    WITHHOLDING,
)

BATCHES_PATH = f"/v1/{BATCHES}/"
DOCUMENTS_PATH = "/v1/documents/"
IDEMPOTENCY_HEADER = "Idempotency-Key"
RETRY_AFTER_SECONDS = "1"
BULK_RETRY_AFTER_SECONDS = "60"
ADMISSION_ERROR_RESPONSES: Mapping[str, tuple[int, Mapping[str, str]]] = {
    BULK_CAPACITY_EXCEEDED: (429, {"Retry-After": BULK_RETRY_AFTER_SECONDS}),
    IN_PROGRESS: (409, {"Retry-After": RETRY_AFTER_SECONDS}),
    NOT_CONFIRMED: (404, {}),
    NOT_FOUND: (404, {}),
    SOURCE_PAYLOAD_EXPIRED: (409, {}),
    SOURCE_UNAVAILABLE: (503, {}),
    UNAVAILABLE: (503, {}),
    DOCUMENT_TOO_LARGE: (413, {}),
    PURCHASE_SETTLEMENT_DISABLED: (403, {}),
    PURCHASE_SETTLEMENT_FOREIGN_SUPPLIER_NOT_SUPPORTED: (422, {}),
    PURCHASE_SETTLEMENT_REIMBURSEMENT_NOT_SUPPORTED: (422, {}),
    PURCHASE_SETTLEMENT_RUC_SUPPLIER_NOT_SUPPORTED: (422, {}),
    DEBIT_NOTE_DISABLED: (403, {}),
    DEBIT_NOTE_FINAL_CONSUMER_NOT_SUPPORTED: (422, {}),
    CREDIT_NOTE_DISABLED: (403, {}),
    REMISSION_GUIDE_DISABLED: (403, {}),
    REMISSION_SUPPORT_NOT_SUPPORTED: (422, {}),
    REMISSION_FOREIGN_CARRIER_NOT_SUPPORTED: (422, {}),
    REMISSION_MULTIPLE_RECIPIENTS_NOT_SUPPORTED: (422, {}),
    WITHHOLDING_DISABLED: (403, {}),
    WITHHOLDING_SUPPORT_NOT_SUPPORTED: (422, {}),
    WITHHOLDING_FOREIGN_PAYMENT_NOT_SUPPORTED: (422, {}),
    INVALID_REQUEST: (400, {}),
    VAT_RATE_MISMATCH: (422, {}),
    SeriesErrorCode.DATE_ORDER_VIOLATION: (422, {}),
    CORRECTION_NOT_ENABLED: (422, {}),
    DOCUMENT_NOT_CORRECTABLE: (422, {}),
    REVISION_CONFLICT: (409, {}),
    MODIFIED_DOCUMENT_NOT_FOUND: (404, {}),
    MODIFIED_DOCUMENT_NOT_AUTHORIZED: (422, {}),
    MODIFIED_DOCUMENT_BUYER_MISMATCH: (422, {}),
    MODIFIED_DOCUMENT_CANCELLATION_PENDING: (422, {}),
    MODIFIED_DOCUMENT_VALUE_EXCEEDED: (422, {}),
    MODIFIED_DOCUMENT_NOT_CREDITABLE: (422, {}),
    MODIFIED_DOCUMENT_NOT_DEBITABLE: (422, {}),
    MODIFIED_DOCUMENT_TAX_RATE_MISMATCH: (422, {}),
}


class InvoiceHandler:
    def __init__(
        self,
        service: AdmissionService,
        validate_invoice: Callable[[PayloadValue], dict[str, PayloadValue]],
        prepare_invoice: Callable[[AdmissionScope, str], str] | None = None,
        *,
        pilot_series: str | None = None,
    ) -> None:
        self._service = service
        self._validate_invoice = validate_invoice
        self._prepare_invoice = prepare_invoice
        self.pilot_series = pilot_series

    def handle(self, scope: AdmissionScope, request: HttpRequest) -> HttpResponse:
        issuer_path = f"/v1/issuers/{quote(scope.issuer_id, safe='')}"
        family = {
            f"{issuer_path}/{INVOICE}": DocumentFamily.INVOICE,
            f"{issuer_path}/{CREDIT_NOTE}": DocumentFamily.CREDIT_NOTE,
            f"{issuer_path}/{DEBIT_NOTE}": DocumentFamily.DEBIT_NOTE,
            f"{issuer_path}/{PURCHASE_SETTLEMENT}": DocumentFamily.PURCHASE_SETTLEMENT,
            f"{issuer_path}/{WAYBILL}": DocumentFamily.REMISSION_GUIDE,
            f"{issuer_path}/{WITHHOLDING}": DocumentFamily.WITHHOLDING,
        }.get(request.path)
        batch = request.path == f"{issuer_path}/{BATCHES}"
        if request.method == "POST" and (family is not None or batch):
            keys = [
                value
                for name, value in request.headers.items()
                if name.casefold() == IDEMPOTENCY_HEADER.casefold()
            ]
            if len(keys) != 1:
                return json_response(400, {"code": INVALID_REQUEST})
            if family is None:
                return self.post_batch(scope, keys[0], request.body)
            return self.post(scope, keys[0], request.body, family)
        if request.method == "GET" and request.path.startswith(DOCUMENTS_PATH):
            identifier = request.path.removeprefix(DOCUMENTS_PATH)
            if identifier and "/" not in identifier:
                return self.get(scope, identifier)
        return json_response(404, {"code": NOT_FOUND})

    def post_batch(self, scope: AdmissionScope, idempotency_key: str, body: str) -> HttpResponse:
        try:
            if len(body.encode("utf-8")) > INLINE_MAX_BYTES:
                return json_response(400, {"code": INVALID_REQUEST})
            payload: PayloadValue = json.loads(body, object_pairs_hook=json_object)
            if not isinstance(payload, dict):
                return json_response(400, {"code": INVALID_REQUEST})
            if not self._permits_batch(payload):
                return json_response(403, {"code": AccessErrorCode.INSUFFICIENT_SCOPE})
            outcome = self._service.admit_batch(scope, idempotency_key, payload)
        except (ValueError, RecursionError):
            return json_response(400, {"code": INVALID_REQUEST})
        except AdmissionError as error:
            return _error(error, batch=True)
        return _accepted(outcome, batch=True)

    def post(
        self,
        scope: AdmissionScope,
        idempotency_key: str,
        body: str,
        family: DocumentFamily = DocumentFamily.INVOICE,
    ) -> HttpResponse:
        try:
            payload: PayloadValue = json.loads(body, object_pairs_hook=json_object)
            validated = self._validate_invoice(payload)
            request = InvoiceRequest.from_payload(scope, idempotency_key, validated, family)
            if not self._permits(request):
                return json_response(403, {"code": AccessErrorCode.INSUFFICIENT_SCOPE})
        except AdmissionError as error:
            return _error(error)
        except (ValueError, RecursionError):
            return json_response(400, {"code": INVALID_REQUEST})
        try:
            before_anchor = (
                partial(self._verify_mapping, body, idempotency_key)
                if self._prepare_invoice is not None and family is DocumentFamily.INVOICE
                else None
            )
            outcome = self._service.admit(request, before_anchor=before_anchor)
        except AdmissionError as error:
            return _error(error)
        except SigningError as error:
            return json_response(422, {"code": error.code})
        return _accepted(outcome)

    def _permits(self, request: InvoiceRequest) -> bool:
        series = request.number.series
        return self.pilot_series in (None, f"{series.establishment}-{series.point}")

    def _permits_batch(self, payload: dict[str, PayloadValue]) -> bool:
        rows = payload.get("rows")
        return self.pilot_series is None or (
            isinstance(rows, list)
            and all(
                isinstance(row, dict)
                and f"{row.get('estab')}-{row.get('ptoEmi')}" == self.pilot_series
                for row in rows
            )
        )

    def correct(self, scope: AdmissionScope, identifier: str, request: HttpRequest) -> HttpResponse:
        keys = [
            value
            for name, value in request.headers.items()
            if name.casefold() == IDEMPOTENCY_HEADER.casefold()
        ]
        if len(keys) != 1:
            return json_response(400, {"code": INVALID_REQUEST})
        try:
            payload: PayloadValue = json.loads(request.body, object_pairs_hook=json_object)
            admission = correction_request(scope, identifier, keys[0], payload)
            if not self._permits(admission):
                return json_response(403, {"code": AccessErrorCode.INSUFFICIENT_SCOPE})
            outcome = self._service.admit(admission)
        except (ValueError, RecursionError):
            return json_response(400, {"code": INVALID_REQUEST})
        except AdmissionError as error:
            return _error(error)
        except SigningError as error:
            return json_response(422, {"code": error.code})
        return _accepted(outcome)

    def _verify_mapping(self, body: str, idempotency_key: str, original: InvoiceRequest) -> None:
        if self._prepare_invoice is None:
            return
        mapped = self._prepare_invoice(original.scope, body)
        if mapped == body:
            return
        try:
            payload = self._validate_invoice(json.loads(mapped, object_pairs_hook=json_object))
            prepared = InvoiceRequest.from_payload(original.scope, idempotency_key, payload)
        except (ValueError, RecursionError):
            raise AdmissionError(UNAVAILABLE) from None
        if prepared.digest != original.digest:
            raise AdmissionError(UNAVAILABLE)

    def get(self, scope: AdmissionScope, document_id: str) -> HttpResponse:
        try:
            outcome = self._service.read(scope, document_id)
        except AdmissionError as error:
            return _error(error)
        return json_response(200, _document(outcome))


def _accepted(outcome: AdmissionOutcome, *, batch: bool = False) -> HttpResponse:
    path = BATCHES_PATH if batch else DOCUMENTS_PATH
    headers = {"Location": f"{path}{outcome.document_id}"}
    if outcome.replay:
        headers["Idempotent-Replay"] = "true"
    return json_response(202, _document(outcome), headers)


def _document(outcome: AdmissionOutcome) -> dict[str, JsonValue]:
    document: dict[str, JsonValue] = {
        "id": outcome.document_id,
        "fiscalStatus": outcome.fiscal_status,
    }
    if outcome.revision is not None:
        document["revision"] = outcome.revision
    if outcome.error_code is not None:
        document["errorCode"] = outcome.error_code
    if outcome.sequential is not None:
        document["secuencial"] = f"{outcome.sequential:09d}"
    return document


def _error(error: AdmissionError, *, batch: bool = False) -> HttpResponse:
    status, headers = ADMISSION_ERROR_RESPONSES.get(error.code, (409, {}))
    if batch and status == 403:
        status = 422
    return json_response(status, {"code": error.code}, headers)
