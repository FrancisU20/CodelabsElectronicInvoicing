from itertools import groupby

from contract.error_statuses import ERROR_STATUSES
from contract.read_texts import read_texts
from invoicing.domain.hashing.canonical_json import JsonValue

SCHEMAS = "#/components/schemas/"
GATEWAY_STATUSES = ("429", "500")


def describe_errors(codes: tuple[str, ...]) -> dict[str, JsonValue]:
    ordered = sorted(codes, key=ERROR_STATUSES.__getitem__)
    grouped = {
        str(status): tuple(group)
        for status, group in groupby(ordered, key=ERROR_STATUSES.__getitem__)
    }
    return {
        status: _response(status, group)
        for status, group in {**grouped, **dict.fromkeys(GATEWAY_STATUSES, ())}.items()
    }


def _response(status: str, codes: tuple[str, ...]) -> JsonValue:
    match read_texts("statuses")[status]:
        case {
            "description": str(description),
            "retry": str(retry),
            "schema": str(schema),
            **extra,
        }:
            gateway = extra.get("gateway")
            examples = gateway if isinstance(gateway, dict) else {}
            return {
                "description": description,
                "x-codelabs-retry": retry,
                **_headers(extra.get("headers")),
                "content": {
                    "application/json": {
                        "schema": {"$ref": f"{SCHEMAS}{schema}"},
                        "examples": {**examples, **dict(_example(code, codes) for code in codes)},
                    }
                },
            }
        case _:
            raise KeyError(status)


def _headers(headers: object) -> dict[str, JsonValue]:
    return {"headers": headers} if isinstance(headers, dict) else {}


def _example(code: str, codes: tuple[str, ...]) -> tuple[str, JsonValue]:
    match _texts(code, codes):
        case {"example": str(name), "summary": str(summary)}:
            return name, {"summary": summary, "value": {"code": code}}
        case _:
            raise KeyError(code)


def _texts(code: str, codes: tuple[str, ...]) -> JsonValue:
    match read_texts("errors")[code]:
        case {"beside": dict(alternatives)} as texts:
            return next((alternatives[name] for name in codes if name in alternatives), texts)
        case texts:
            return texts
