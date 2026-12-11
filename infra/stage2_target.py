from dataclasses import dataclass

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

    @property
    def active(self) -> bool:
        return self.simulator is not None
