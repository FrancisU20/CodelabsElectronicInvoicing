from dataclasses import dataclass

from invoicing.domain.states.fiscal_status import FiscalStatus


@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    status: FiscalStatus | None = None
    evidence: bytes | None = None
    number: str | None = None
    timestamp: str | None = None
    ignored: int = 0
    unclassified: bool = False
    rejection_codes: tuple[str, ...] = ()
