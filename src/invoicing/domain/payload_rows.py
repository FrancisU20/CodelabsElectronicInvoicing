from invoicing.domain.hashing.canonical_json import JsonValue


def rows(value: JsonValue) -> list[dict[str, JsonValue]]:
    if not isinstance(value, list) or not value:
        raise ValueError("Expected payload rows")
    return [_row(element) for element in value]


def _row(value: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise ValueError("Expected a payload object")
    return value
