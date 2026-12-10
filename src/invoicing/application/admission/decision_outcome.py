from enum import StrEnum


class DecisionOutcome(StrEnum):
    COMMITTED = "COMMITTED"
    SUPERSEDED = "SUPERSEDED"
    ABANDONED = "ABANDONED"
