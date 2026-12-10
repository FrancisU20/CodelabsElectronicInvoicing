from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True, slots=True)
class OutboxTiming:
    claim_timeout: timedelta
    published_timeout: timedelta

    def __post_init__(self) -> None:
        if min(self.claim_timeout, self.published_timeout) < timedelta(milliseconds=1):
            raise ValueError("Outbox deadlines must be positive at millisecond resolution")
