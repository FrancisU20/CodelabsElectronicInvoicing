from urllib.parse import parse_qs, quote, urlsplit

from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.feed.change_feed import ChangeFeed
from invoicing.application.feed.feed_error import (
    INVALID_CURSOR,
    INVALID_REQUEST,
    RESYNC_REQUIRED,
    SNAPSHOT_NOT_READY,
    UNAVAILABLE,
    FeedError,
)
from invoicing.application.feed.feed_keys import PAGE_LIMIT
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.handlers.http_json import json_response
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse

CHANGES_ROUTE = "changes"
SNAPSHOT_ROUTE = "snapshot"
ERROR_STATUS = {
    INVALID_REQUEST: 400,
    INVALID_CURSOR: 400,
    RESYNC_REQUIRED: 410,
    SNAPSHOT_NOT_READY: 503,
    UNAVAILABLE: 503,
}
NO_STORE = {"Cache-Control": "no-store"}


class FeedHandler:
    def __init__(self, feed: ChangeFeed) -> None:
        self._feed = feed

    def handle(self, scope: AdmissionScope, request: HttpRequest) -> HttpResponse:
        try:
            url = urlsplit(request.path)
            issuer = quote(scope.issuer_id, safe="")
            routes = {
                f"/v1/issuers/{issuer}/{name}": name for name in (CHANGES_ROUTE, SNAPSHOT_ROUTE)
            }
            route = routes.get(url.path)
            if route is None or request.method != "GET" or url.netloc or url.scheme or url.fragment:
                return json_response(404, {"code": "NOT_FOUND"}, NO_STORE)
            cursor, limit = _parameters(url.query)
            return json_response(200, self._read(scope, route, cursor, limit), NO_STORE)
        except FeedError as error:
            code = str(error)
            return json_response(ERROR_STATUS.get(code, 503), {"code": code}, NO_STORE)
        except ValueError:
            return json_response(400, {"code": INVALID_REQUEST}, NO_STORE)

    def _read(
        self, scope: AdmissionScope, route: str, cursor: str | None, limit: int
    ) -> dict[str, JsonValue]:
        if route == CHANGES_ROUTE:
            page = self._feed.changes(scope.target, cursor, limit)
            return {
                "events": [entry.fields() for entry in page.entries],
                "cursor": page.cursor,
                "hasMore": page.has_more,
            }
        snapshot = self._feed.snapshot(scope.target, cursor, limit)
        return {
            "documents": [entry.fields() for entry in snapshot.entries],
            "feedCursor": snapshot.feed_cursor,
            "nextPage": snapshot.next_page,
        }


def _parameters(query: str) -> tuple[str | None, int]:
    params = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=2)
    if params.keys() - {"cursor", "limit"} or any(len(values) != 1 for values in params.values()):
        raise FeedError(INVALID_REQUEST)
    limit = params.get("limit", [str(PAGE_LIMIT)])[0]
    cursor = params.get("cursor")
    if not limit.isascii() or not limit.isdecimal() or (cursor is not None and not cursor[0]):
        raise FeedError(INVALID_REQUEST)
    return (cursor[0] if cursor is not None else None), int(limit)
