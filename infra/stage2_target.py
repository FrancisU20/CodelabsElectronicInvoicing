from dataclasses import dataclass

from infra.certification_scope import ENVIRONMENT, STAGE
from infra.foundation_stack import FoundationStack
from infra.simulator_stack import SimulatorStack
from infra.stage2_settings import Stage2Settings
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@dataclass(frozen=True, slots=True)
class Stage2Target:
    name: str
    fiscal: FiscalEnvironment
    foundation: FoundationStack
    settings: Stage2Settings
    simulator: SimulatorStack | None = None

    def __post_init__(self) -> None:
        if self.pilot and (
            self.fiscal != FiscalEnvironment.CERTIFICATION or self.simulator is not None
        ):
            raise ValueError("The certification pilot requires Celcer")

    def rule_name(self, purpose: str) -> str | None:
        if self.name == ENVIRONMENT:
            return f"{STAGE}-{purpose}"
        return None

    @property
    def pilot(self) -> bool:
        return self.name == ENVIRONMENT and self.settings.certification_pilot

    @property
    def interactive(self) -> bool:
        return self.active or self.pilot

    @property
    def active(self) -> bool:
        return self.simulator is not None
