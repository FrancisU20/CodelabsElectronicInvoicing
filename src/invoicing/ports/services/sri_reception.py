from dataclasses import dataclass

from invoicing.ports.services.reception_status import ReceptionStatus


@dataclass(frozen=True, slots=True)
class SriReception:
    status: ReceptionStatus
    codes: tuple[str, ...] = ()
    response: bytes | None = None
