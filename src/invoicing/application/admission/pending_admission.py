from dataclasses import dataclass

from invoicing.application.admission.admission_target import AdmissionTarget


@dataclass(frozen=True, slots=True)
class PendingAdmission:
    target: AdmissionTarget
    admission_key: str
    document_id: str
    external_id: str
    due_at: int | None
