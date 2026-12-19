from collections.abc import Mapping
from dataclasses import dataclass
from re import fullmatch
from uuid import UUID

REHEARSAL_PREFIX = "invoicing-rehearsal-"
WORKER_GENERATION = "WORKER_GENERATION"


@dataclass(frozen=True, slots=True)
class RehearsalBinding:
    source: str
    run: UUID
    identity: str
    generation: int
    stream: str
    workers: frozenset[str]
    settings: tuple[tuple[str, str], ...]
    staging: str

    @property
    def table(self) -> str:
        return f"{self.source}-restore-{self.run.hex}"

    def __post_init__(self) -> None:
        if (
            not fullmatch(REHEARSAL_PREFIX + r"restore-[a-f0-9]{32}", self.source)
            or not self.run.int
            or self.source.endswith(self.run.hex)
            or not fullmatch("[a-f0-9]{64}", self.identity)
            or type(self.generation) is not int
            or self.generation < 1
            or f":table/{self.table}/stream/" not in self.stream
            or not self.workers
        ):
            raise ValueError("Invalid rehearsal binding")

    def require_worker(self, name: str, variables: Mapping[str, object]) -> None:
        if name not in self.workers:
            if variables:
                raise ValueError("Unexpected stateless configuration")
            return
        if (
            any(variables.get(key) != value for key, value in self.settings)
            or variables.get("STAGING_BUCKET") != (self.staging if name == "api" else None)
            or variables.get("STATE_TABLE") != self.table
            or variables.get("REHEARSAL_IDENTITY") != self.identity
            or variables.get("REHEARSAL_RUN") != self.run.hex
            or variables.get(WORKER_GENERATION) != str(self.generation)
        ):
            raise ValueError("Unexpected rehearsal worker binding")
