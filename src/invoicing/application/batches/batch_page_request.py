from dataclasses import dataclass

from invoicing.application.batches.batch_counters import TERMINAL_STATES
from invoicing.application.feed.feed_keys import PAGE_LIMIT
from invoicing.domain.states.fiscal_status import FiscalStatus


@dataclass(frozen=True, slots=True)
class BatchPageRequest:
    state: str | None
    limit: int
    cursor: str | None

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= PAGE_LIMIT or self.cursor == "":
            raise ValueError("Invalid batch page")
        if (
            self.state is not None
            and self.state not in FiscalStatus
            and self.state not in TERMINAL_STATES
        ):
            raise ValueError("Invalid batch row state")
