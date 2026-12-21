from dataclasses import dataclass

from invoicing.domain.states.fiscal_status import FiscalStatus


@dataclass(frozen=True, slots=True)
class AdmissionOutcome:
    document_id: str
    fiscal_status: FiscalStatus
    replay: bool = False
    revision: int | None = None
    error_code: str | None = None
    sequential: int | None = None
