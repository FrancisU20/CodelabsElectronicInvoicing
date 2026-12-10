from dataclasses import dataclass

from invoicing.ports.services.reception_status import ReceptionStatus


@dataclass(frozen=True, slots=True)
class SriReception:
    status: ReceptionStatus
    code: str | None = None
