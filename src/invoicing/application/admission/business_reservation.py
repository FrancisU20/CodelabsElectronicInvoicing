from dataclasses import dataclass

from invoicing.application.admission.correction_identity import CorrectionIdentity
from invoicing.domain.states.reservation_state import ReservationState


@dataclass(frozen=True, slots=True)
class BusinessReservation:
    owner: str
    document_id: str
    digest: str
    state: ReservationState
    correction: CorrectionIdentity | None = None
