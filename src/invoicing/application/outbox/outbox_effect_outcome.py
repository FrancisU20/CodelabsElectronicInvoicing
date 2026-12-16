from enum import StrEnum


class OutboxEffectOutcome(StrEnum):
    APPLIED = "APPLIED"
    ALREADY_DONE = "ALREADY_DONE"
    RETRY = "RETRY"
    PUBLICATION_PENDING = "PUBLICATION_PENDING"
    IGNORED = "IGNORED"
