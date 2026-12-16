from dataclasses import dataclass

from invoicing.application.admission.admission_records import batch_reference_key, business_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.correction_identity import CorrectionIdentity
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class PendingAdmission:
    target: AdmissionTarget
    admission_key: str
    document_id: str
    external_id: str
    due_at: int | None
    correction: CorrectionIdentity | None = None
    batch: bool = False

    @property
    def reservation_key(self) -> StateKey:
        if self.correction is not None:
            return self.correction.reservation_key
        reference = batch_reference_key if self.batch else business_key
        return reference(self.target, self.external_id)
