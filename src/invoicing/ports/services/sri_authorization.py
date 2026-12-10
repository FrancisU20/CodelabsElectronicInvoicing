from dataclasses import dataclass

from invoicing.ports.services.authorization_status import AuthorizationStatus


@dataclass(frozen=True, slots=True)
class SriAuthorization:
    status: AuthorizationStatus
    evidence: bytes | None = None
