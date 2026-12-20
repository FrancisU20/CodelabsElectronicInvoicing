from dataclasses import dataclass

from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_message import SriMessage
from invoicing.ports.services.transport_failure import TransportFailure


@dataclass(frozen=True, slots=True)
class SriReception:
    status: ReceptionStatus
    codes: tuple[str, ...] = ()
    response: bytes | None = None
    messages: tuple[SriMessage, ...] = ()
    transport_failure: TransportFailure | None = None
    processing_key_verified: bool = False
    client_error: bool = False
