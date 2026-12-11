from enum import StrEnum


class DispatchLane(StrEnum):
    INTERACTIVE = "issue-interactive"
    BULK = "issue-bulk"
