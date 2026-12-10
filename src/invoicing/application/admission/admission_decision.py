from dataclasses import dataclass
from datetime import datetime

from invoicing.application.admission.decision_outcome import DecisionOutcome


@dataclass(frozen=True, slots=True)
class AdmissionDecision:
    outcome: DecisionOutcome
    document_id: str | None = None
    digest: str | None = None
    decided_at: datetime | None = None
