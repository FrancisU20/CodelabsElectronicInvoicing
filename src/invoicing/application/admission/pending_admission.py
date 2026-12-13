from dataclasses import dataclass

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.correction_identity import CorrectionIdentity


@dataclass(frozen=True, slots=True)
class PendingAdmission:
    target: AdmissionTarget
    admission_key: str
    document_id: str
    external_id: str
    due_at: int | None
    correction: CorrectionIdentity | None = None
