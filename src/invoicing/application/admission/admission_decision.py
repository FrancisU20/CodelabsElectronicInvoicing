from dataclasses import dataclass
from datetime import datetime

COMMITTED = "COMMITTED"
SUPERSEDED = "SUPERSEDED"
ABANDONED_OUTCOME = "ABANDONED"


@dataclass(frozen=True, slots=True)
class AdmissionDecision:
    outcome: str
    document_id: str | None = None
    digest: str | None = None
    decided_at: datetime | None = None
