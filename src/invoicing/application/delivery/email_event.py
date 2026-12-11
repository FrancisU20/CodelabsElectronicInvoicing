from dataclasses import dataclass
from datetime import datetime

from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

SUPPRESSING_EVENTS = frozenset({DeliveryStatus.COMPLAINED, DeliveryStatus.BOUNCED})


@dataclass(frozen=True, slots=True)
class EmailEvent:
    environment: FiscalEnvironment
    issuer_id: str
    event_id: str
    attempt_id: str
    recipient: str
    status: DeliveryStatus
    occurred_at: datetime

    def __post_init__(self) -> None:
        if self.occurred_at.utcoffset() is None:
            raise ValueError("Email event requires an explicit timezone")
        if len(self.event_id) != 26 or not self.event_id.isascii() or not self.event_id.isalnum():
            raise ValueError("Invalid email event identifier")

    @property
    def suppresses(self) -> bool:
        return self.status in SUPPRESSING_EVENTS
