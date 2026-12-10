from dataclasses import dataclass

RESERVED = "RESERVED"
ACTIVE = "ACTIVE"
PENDING = "PENDING"


@dataclass(frozen=True, slots=True)
class BusinessReservation:
    owner: str
    document_id: str
    digest: str
    state: str
