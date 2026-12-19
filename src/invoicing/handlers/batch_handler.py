from urllib.parse import parse_qs, urlsplit

from invoicing.application.admission.admission_error import INVALID_REQUEST, AdmissionError
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.batches.batch_page_request import BatchPageRequest
from invoicing.application.batches.batch_queries import BatchQueries
from invoicing.application.feed.feed_keys import PAGE_LIMIT
from invoicing.handlers.http_json import json_response
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.invoice_handler import ADMISSION_ERROR_RESPONSES
from invoicing.handlers.m2m_route import BATCH_ITEMS, M2mRoute

NO_STORE = {"Cache-Control": "no-store"}


class BatchHandler:
    def __init__(self, queries: BatchQueries) -> None:
        self._queries = queries

    def handle(self, scope: AdmissionScope, route: M2mRoute, request: HttpRequest) -> HttpResponse:
        try:
            query = urlsplit(request.path).query
            page = _page(query) if route.action == BATCH_ITEMS else None
            if query and page is None:
                raise ValueError("Unexpected query")
            return json_response(200, self._queries.read(scope, route.resource_id, page), NO_STORE)
        except AdmissionError as error:
            status, _ = ADMISSION_ERROR_RESPONSES.get(error.code, (503, {}))
            return json_response(status, {"code": error.code}, NO_STORE)
        except ValueError:
            return json_response(400, {"code": INVALID_REQUEST}, NO_STORE)


def _page(query: str) -> BatchPageRequest:
    fields = parse_qs(query, strict_parsing=True, keep_blank_values=True, max_num_fields=3)
    if fields.keys() - {"cursor", "limit", "state"} or any(
        len(values) != 1 for values in fields.values()
    ):
        raise ValueError("Invalid batch query")
    limit = fields.get("limit", [str(PAGE_LIMIT)])[0]
    if not limit.isascii() or not limit.isdecimal():
        raise ValueError("Invalid batch limit")
    params = {name: values[0] for name, values in fields.items()}
    return BatchPageRequest(params.get("state"), int(limit), params.get("cursor"))
