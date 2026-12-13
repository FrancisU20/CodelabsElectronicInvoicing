from dataclasses import dataclass

from invoicing.domain.states.reservation_state import ReservationState


@dataclass(frozen=True, slots=True)
class BusinessReservation:
    owner: str
    document_id: str
    digest: str
    state: ReservationState
