import json
from collections.abc import Mapping

from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.hashing.canonical_json import json_object as json_object
from invoicing.handlers.http_response import HttpResponse


def json_response(
    status: int, body: Mapping[str, JsonValue], headers: Mapping[str, str] | None = None
) -> HttpResponse:
    return HttpResponse(
        status, {"Content-Type": "application/json", **(headers or {})}, json.dumps(dict(body))
    )
