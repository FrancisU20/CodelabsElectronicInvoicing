from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FeedPosition:
    generation: int
    sequence: int
    after: str | None = None
