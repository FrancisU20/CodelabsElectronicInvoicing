from dataclasses import dataclass

from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.ports.services.reception_status import ReceptionStatus


@dataclass(frozen=True, slots=True)
class TurnReceipt:
    series: SeriesIdentity
    attempt_id: str
    turn_version: int
    outcome: ReceptionStatus
    classified_return: bool = False

    @property
    def advances_series(self) -> bool:
        return self.outcome == ReceptionStatus.RECEIVED or (
            self.outcome == ReceptionStatus.RETURNED and self.classified_return
        )
