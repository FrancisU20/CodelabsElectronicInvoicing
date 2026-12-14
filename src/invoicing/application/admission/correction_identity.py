from dataclasses import dataclass

from invoicing.ports.state.state_key import StateKey

CORRECTION_OPERATION = "CORRECTION"
CORRECTION_OWNER = "correctionOwnerAdmissionKey"
CORRECTION_ENABLED = "correctionEnabled"


@dataclass(frozen=True, slots=True)
class CorrectionIdentity:
    document_id: str
    reference: str
    base_revision: int

    @property
    def revision(self) -> int:
        return self.base_revision + 1

    @property
    def reservation_key(self) -> StateKey:
        return StateKey(f"DOC#{self.document_id}", f"CORRREF#{self.reference}")
