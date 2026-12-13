from collections.abc import Mapping
from re import fullmatch
from typing import TypeGuard


def record(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict) and all(isinstance(key, str) for key in value)


def text(payload: Mapping[str, object], field: str) -> str:
    value = payload.get(field)
    if not isinstance(value, str) or not value or len(value) > 256:
        raise ValueError(f"Invalid {field}")
    return value


def identifier(payload: Mapping[str, object], field: str) -> str:
    value = text(payload, field)
    if not fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise ValueError(f"Invalid {field}")
    return value


def number(payload: Mapping[str, object], field: str, default: int, maximum: int) -> int:
    value = payload.get(field, default)
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"Invalid {field}")
    return value
