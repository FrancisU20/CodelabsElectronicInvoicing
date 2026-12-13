from dataclasses import dataclass

from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class TemplateScope:
    environment: FiscalEnvironment
    issuer_id: str

    def __post_init__(self) -> None:
        if not self.issuer_id or "/" in self.issuer_id:
            raise ValueError("Invalid template issuer")

    def key(self, sort_key: str) -> StateKey:
        return StateKey(f"TEMPLATE#{self.environment}#{self.issuer_id}", sort_key)
