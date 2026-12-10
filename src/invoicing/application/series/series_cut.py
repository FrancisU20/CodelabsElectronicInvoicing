from dataclasses import dataclass
from datetime import date

from invoicing.application.series.series_identity import MAX_SEQUENTIAL
from invoicing.ports.state.state_value import StateValue


@dataclass(frozen=True, slots=True)
class SeriesCut:
    sequential: int
    issue_date: date | None
    evidence: str

    def __post_init__(self) -> None:
        if type(self.sequential) is not int or not 0 <= self.sequential <= MAX_SEQUENTIAL:
            raise ValueError("Invalid ERP cut sequential")
        if (self.sequential == 0) != (self.issue_date is None) or not self.evidence.strip():
            raise ValueError("Invalid ERP cut evidence")

    def to_record(self) -> dict[str, StateValue]:
        return {
            "cutSequential": self.sequential,
            "cutDate": self.issue_date.isoformat() if self.issue_date else None,
            "cutEvidence": self.evidence,
        }
