import re
from dataclasses import dataclass

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@dataclass(frozen=True, slots=True)
class AdmissionScope:
    issuer_id: str
    client_id: str
    environment: FiscalEnvironment
    activation_generation: int
    issuer_ruc: str
    custody: CustodyPolicy = CustodyPolicy()

    enforce_profile: bool = False

    @property
    def target(self) -> AdmissionTarget:
        return AdmissionTarget(self.issuer_id, self.environment)

    def __post_init__(self) -> None:
        if not self.issuer_id or "/" in self.issuer_id or not self.client_id:
            raise ValueError("Invalid admission scope")
        if type(self.activation_generation) is not int or self.activation_generation < 0:
            raise ValueError("Invalid activation generation")
        if not re.fullmatch(r"[0-9]{13}", self.issuer_ruc):
            raise ValueError("Invalid issuer RUC")
