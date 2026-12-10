import json
from collections.abc import Callable
from urllib.parse import quote

from invoicing.application.admission.admission_error import (
    IN_PROGRESS,
    NOT_FOUND,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_outcome import AdmissionOutcome
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.domain.hashing.canonical_json import PayloadValue
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse

DOCUMENTS_PATH = "/v1/documents/"
IDEMPOTENCY_HEADER = "Idempotency-Key"
RETRY_AFTER_SECONDS = "1"
INVALID_REQUEST = "INVALID_REQUEST"


class InvoiceHandler:
    def __init__(
        self,
        service: AdmissionService,
        validate_invoice: Callable[[PayloadValue], dict[str, PayloadValue]],
    ) -> None:
        self._service = service
        self._validate_invoice = validate_invoice

    def handle(self, scope: AdmissionScope, request: HttpRequest) -> HttpResponse:
        invoice_path = f"/v1/issuers/{quote(scope.issuer_id, safe='')}/invoices"
        if request.method == "POST" and request.path == invoice_path:
            keys = [
                value
                for name, value in request.headers.items()
                if name.casefold() == IDEMPOTENCY_HEADER.casefold()
            ]
            if len(keys) != 1:
                return _json(400, {"code": INVALID_REQUEST})
            return self.post(scope, keys[0], request.body)
        if request.method == "GET" and request.path.startswith(DOCUMENTS_PATH):
            identifier = request.path.removeprefix(DOCUMENTS_PATH)
            if identifier and "/" not in identifier:
                return self.get(scope, identifier)
        return _json(404, {"code": NOT_FOUND})

    def post(self, scope: AdmissionScope, idempotency_key: str, body: str) -> HttpResponse:
        try:
            payload: PayloadValue = json.loads(body, object_pairs_hook=_json_object)
            validated = self._validate_invoice(payload)
            request = InvoiceRequest.from_payload(scope, idempotency_key, validated)
        except (ValueError, RecursionError):
            return _json(400, {"code": INVALID_REQUEST})
        try:
            outcome = self._service.admit(request)
        except AdmissionError as error:
            return _error(error)
        headers = {"Location": f"{DOCUMENTS_PATH}{outcome.document_id}"}
        if outcome.replay:
            headers["Idempotent-Replay"] = "true"
        return _json(202, _document(outcome), headers)

    def get(self, scope: AdmissionScope, document_id: str) -> HttpResponse:
        try:
            outcome = self._service.read(scope, document_id)
        except AdmissionError as error:
            return _error(error)
        return _json(200, _document(outcome))


def _document(outcome: AdmissionOutcome) -> dict[str, str]:
    return {"id": outcome.document_id, "fiscalStatus": outcome.fiscal_status}


def _json_object(pairs: list[tuple[str, PayloadValue]]) -> dict[str, PayloadValue]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate request field")
    return fields


def _error(error: AdmissionError) -> HttpResponse:
    match error.code:
        case "ADMISSION_IN_PROGRESS":
            return _json(409, {"code": IN_PROGRESS}, {"Retry-After": RETRY_AFTER_SECONDS})
        case "ADMISSION_NOT_CONFIRMED" | "DOCUMENT_NOT_FOUND":
            return _json(404, {"code": error.code})
        case "ADMISSION_UNAVAILABLE":
            return _json(503, {"code": UNAVAILABLE})
        case _:
            return _json(409, {"code": error.code})


def _json(status: int, body: dict[str, str], headers: dict[str, str] | None = None) -> HttpResponse:
    return HttpResponse(
        status, {"Content-Type": "application/json", **(headers or {})}, json.dumps(body)
    )
