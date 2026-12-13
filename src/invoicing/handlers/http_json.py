import json
from collections.abc import Mapping

from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.handlers.http_response import HttpResponse


def json_object(pairs: list[tuple[str, PayloadValue]]) -> dict[str, PayloadValue]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate request field")
    return fields


def json_response(
    status: int, body: Mapping[str, JsonValue], headers: Mapping[str, str] | None = None
) -> HttpResponse:
    return HttpResponse(
        status, {"Content-Type": "application/json", **(headers or {})}, json.dumps(dict(body))
    )
