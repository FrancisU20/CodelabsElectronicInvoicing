from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@dataclass(frozen=True)
class RestoreRun:
    run_id: UUID
    environment: FiscalEnvironment
    point: datetime
    generation: int

    def __post_init__(self) -> None:
        if self.point.utcoffset() != UTC.utcoffset(None) or self.generation < 1:
            raise ValueError("Expected UTC recovery point and positive generation")

    @property
    def prefix(self) -> str:
        return f"restores/{self.run_id}/{self.environment}/"

    def table_name(self, source: str) -> str:
        return f"{source}-restore-{self.run_id.hex}"
