from enum import StrEnum


class OutboxEffectOutcome(StrEnum):
    APPLIED = "APPLIED"
    ALREADY_DONE = "ALREADY_DONE"
    RETRY = "RETRY"
    IGNORED = "IGNORED"
