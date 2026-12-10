from dataclasses import dataclass

from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@dataclass(frozen=True, slots=True)
class AdmissionTarget:
    issuer_id: str
    environment: FiscalEnvironment
