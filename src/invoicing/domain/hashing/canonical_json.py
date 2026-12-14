import json
from datetime import date, datetime
from unicodedata import normalize

from invoicing.domain.hashing.scaled_decimal import ScaledDecimal

type JsonValue = None | bool | int | str | list[JsonValue] | dict[str, JsonValue]
type PayloadValue = (
    None
    | bool
    | int
    | float
    | str
    | date
    | ScaledDecimal
    | list[PayloadValue]
    | dict[str, PayloadValue]
)


def canonical_json_bytes(value: JsonValue) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def normalize_payload(value: PayloadValue) -> JsonValue:
    match value:
        case ScaledDecimal():
            return value.canonical_text()
        case datetime() | float():
            raise ValueError("Payload requires civil dates and integer JSON numbers")
        case date():
            return value.isoformat()
        case str():
            if value != value.strip():
                raise ValueError("Payload strings cannot have leading or trailing whitespace")
            return normalize("NFC", value)
        case list():
            return [normalize_payload(element) for element in value]
        case dict():
            return _normalize_object(value)
        case _:
            return value


def _normalize_object(value: dict[str, PayloadValue]) -> dict[str, JsonValue]:
    if any(key and not key.isascii() for key in value):
        raise ValueError("Payload object keys must be ASCII")
    return {
        key: normalize_payload(element) for key, element in value.items() if element is not None
    }


def json_object(pairs: list[tuple[str, PayloadValue]]) -> dict[str, PayloadValue]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate request field")
    return fields
