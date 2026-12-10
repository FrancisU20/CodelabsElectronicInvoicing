from dataclasses import dataclass

from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@dataclass(frozen=True, slots=True)
class AdmissionScope:
    issuer_id: str
    client_id: str
    environment: FiscalEnvironment
    activation_generation: int

    def __post_init__(self) -> None:
        if not self.issuer_id or "/" in self.issuer_id or not self.client_id:
            raise ValueError("Invalid admission scope")
        if type(self.activation_generation) is not int or self.activation_generation < 0:
            raise ValueError("Invalid activation generation")
