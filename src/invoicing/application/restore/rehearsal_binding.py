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
    routes: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = ()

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

    @property
    def queue_prefix(self) -> str:
        region, account = self.stream.split(":")[3:5]
        return f"arn:aws:sqs:{region}:{account}:{REHEARSAL_PREFIX}{self.run.hex}-"

    def require_external(self, variables: Mapping[str, str]) -> None:
        destinations = {
            value.rstrip("/")
            for _, routes in self.routes
            for key, value in routes
            if key != "DISPATCH_LANE"
        }
        prefix = f"{REHEARSAL_PREFIX}{self.run.hex}-"
        if any(
            value.rstrip("/") in destinations
            or self.queue_prefix in value
            or ("/" + prefix in value and ".amazonaws.com/" in value)
            for value in variables.values()
        ):
            raise ValueError("Unexpected external rehearsal route")

    def require_worker(self, name: str, variables: Mapping[str, object]) -> None:
        if name not in self.workers:
            if variables:
                raise ValueError("Unexpected stateless configuration")
            return
        expected = dict(self.settings)
        additions = dict(self.routes).get(name, ())
        if any(key in expected for key, _ in additions):
            raise ValueError("Conflicting rehearsal settings")
        expected.update(additions)
        if name == "api":
            expected["STAGING_BUCKET"] = self.staging
        if (
            variables != expected
            or variables.get("STATE_TABLE") != self.table
            or variables.get("REHEARSAL_IDENTITY") != self.identity
            or variables.get("REHEARSAL_RUN") != self.run.hex
            or variables.get(WORKER_GENERATION) != str(self.generation)
        ):
            raise ValueError("Unexpected rehearsal worker binding")
