import json

from invoicing.application.admission.admission_error import (
    INVALID_REQUEST,
    NOT_FOUND,
    SOURCE_PAYLOAD_EXPIRED,
    SOURCE_UNAVAILABLE,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.document_actions.action_admission import ActionAdmission
from invoicing.application.document_actions.action_kind import ActionKind
from invoicing.application.document_actions.action_request import ActionRequest
from invoicing.application.document_actions.action_transaction import (
    CANCELLATION_ALREADY_RECORDED,
    DOCUMENT_NOT_AUTHORIZED,
)
from invoicing.application.document_actions.cancellation_rules import (
    CANCELLATION_RESULT_CONFLICT,
    DOCUMENT_HAS_CREDIT_NOTES,
    DOCUMENT_HAS_DEBIT_NOTES,
    DOCUMENT_NOT_CANCELLABLE,
)
from invoicing.domain.hashing.canonical_json import JsonValue, json_object
from invoicing.handlers.http_json import json_response
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import IDEMPOTENCY_HEADER
from invoicing.handlers.m2m_route import CANCELLATIONS, REDELIVERIES, M2mRoute

STATUSES = {
    NOT_FOUND: 404,
    SOURCE_PAYLOAD_EXPIRED: 409,
    SOURCE_UNAVAILABLE: 503,
    UNAVAILABLE: 503,
    DOCUMENT_HAS_CREDIT_NOTES: 422,
    DOCUMENT_HAS_DEBIT_NOTES: 422,
    CANCELLATION_ALREADY_RECORDED: 422,
    DOCUMENT_NOT_CANCELLABLE: 422,
    DOCUMENT_NOT_AUTHORIZED: 422,
    CANCELLATION_RESULT_CONFLICT: 409,
}


class DocumentActionHandler:
    def __init__(self, service: ActionAdmission) -> None:
        self._service = service

    def handle(self, scope: AdmissionScope, route: M2mRoute, request: HttpRequest) -> HttpResponse:
        keys = [
            value
            for name, value in request.headers.items()
            if name.casefold() == IDEMPOTENCY_HEADER.casefold()
        ]
        if len(keys) != 1:
            return json_response(400, {"code": INVALID_REQUEST})
        try:
            payload: JsonValue = json.loads(request.body, object_pairs_hook=json_object)
            if not isinstance(payload, dict):
                raise ValueError("Body must be an object")
            kind = _kind(route.action, payload)
            operation = ActionRequest.read(scope, route.resource_id, kind, keys[0], payload)
            receipt = self._service.admit(operation)
        except (ValueError, RecursionError):
            return json_response(400, {"code": INVALID_REQUEST})
        except AdmissionError as error:
            return json_response(STATUSES.get(error.code, 409), {"code": error.code})
        body: dict[str, JsonValue] = {
            kind.reference_field: receipt.reference,
            "revision": receipt.revision,
        }
        if receipt.nominal_deadline is not None:
            body["nominalDeadline"] = receipt.nominal_deadline.isoformat()
            if receipt.deadline_warning:
                body["warning"] = "CANCELLATION_NOMINAL_DEADLINE_PASSED"
        headers = {"Location": f"/v1/documents/{route.resource_id}"}
        if receipt.replay:
            headers["Idempotent-Replay"] = "true"
        return json_response(202, body, headers)


def _kind(action: str, payload: dict[str, JsonValue]) -> ActionKind:
    if action == REDELIVERIES:
        return ActionKind.REDELIVERY
    if action == CANCELLATIONS:
        return ActionKind.CANCELLATION_RESULT if "outcome" in payload else ActionKind.CANCELLATION
    raise ValueError("Invalid action route")
