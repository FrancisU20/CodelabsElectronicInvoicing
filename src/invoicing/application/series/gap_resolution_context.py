from dataclasses import dataclass
from datetime import datetime

from invoicing.application.series.gap_resolution_request import GapResolutionRequest
from invoicing.application.series.series_counter import SeriesCounter
from invoicing.application.series.series_document import SeriesDocument
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class GapResolutionContext:
    request: GapResolutionRequest
    counter: SeriesCounter
    waiting: SeriesDocument
    key: StateKey
    digest: str
    client_id: str
    at: datetime
