from dataclasses import dataclass

from invoicing.application.admission.admission_target import AdmissionTarget


@dataclass(frozen=True, slots=True)
class DocumentProgress:
    target: AdmissionTarget
    identifier: str
    revision: int
