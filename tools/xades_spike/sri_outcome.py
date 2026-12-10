from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SriOutcome:
    status: str
    codes: tuple[str, ...]
