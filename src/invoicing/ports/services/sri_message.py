from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SriMessage:
    identifier: str
    message: str | None
    kind: str | None
