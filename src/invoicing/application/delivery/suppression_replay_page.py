from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SuppressionReplayPage:
    enumerated: int
    applied: int
    next_cursor: str | None
