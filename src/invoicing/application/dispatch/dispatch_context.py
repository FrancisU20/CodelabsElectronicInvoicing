from dataclasses import dataclass

from invoicing.application.dispatch.dispatch_attempt import DispatchAttempt
from invoicing.application.series.series_counter import SeriesCounter


@dataclass(frozen=True, slots=True)
class DispatchContext:
    attempt: DispatchAttempt
    counter: SeriesCounter
