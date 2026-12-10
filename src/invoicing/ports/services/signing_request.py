from dataclasses import dataclass

from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@dataclass(frozen=True, slots=True)
class SigningRequest:
    document_id: str
    issuer_id: str
    environment: FiscalEnvironment
    unsigned_xml: bytes
    revision: int = 1
