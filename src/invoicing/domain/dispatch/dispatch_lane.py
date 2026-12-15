from enum import StrEnum

from invoicing.domain.batch_row import is_batch_row


class DispatchLane(StrEnum):
    INTERACTIVE = "issue-interactive"
    BULK = "issue-bulk"


def lane_for(identifier: str, default: DispatchLane) -> DispatchLane:
    return DispatchLane.BULK if is_batch_row(identifier) else default
