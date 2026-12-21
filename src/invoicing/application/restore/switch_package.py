from dataclasses import dataclass
from re import fullmatch

from invoicing.application.restore.rehearsal_binding import (
    REHEARSAL_PREFIX,
    WORKER_GENERATION,
    RehearsalBinding,
)
from invoicing.application.restore.switch_inventory import SWEEPER, SwitchInventory

PUBLISHER = "outbox-publisher"
PILOT_ISSUER = "PRODUCTION_PILOT_ISSUER"
PILOT_STREAM = "PRODUCTION_PILOT_STREAM"


@dataclass(frozen=True, slots=True)
class SwitchPackage:
    digest: str
    workers: frozenset[str]
    stateless: frozenset[str]
    binding: RehearsalBinding | None = None
    pilot_issuer: str | None = None

    @property
    def identity(self) -> str | None:
        return self.binding.identity if self.binding else None

    def require_source(self, source: str, generation_key: str) -> None:
        if self.pilot_issuer and generation_key == WORKER_GENERATION:
            raise ValueError("Unexpected rehearsal generation for pilot")
        if self.binding is None:
            if source.startswith(REHEARSAL_PREFIX):
                raise ValueError("Missing rehearsal binding")
            return
        if self.binding.source != source or generation_key != WORKER_GENERATION:
            raise ValueError("Unexpected rehearsal source or generation key")

    def __post_init__(self) -> None:
        if self.pilot_issuer is not None and (
            self.binding or not fullmatch("[A-Za-z0-9_-]{1,80}", self.pilot_issuer)
        ):
            raise ValueError("Invalid pilot package")
        if (
            not fullmatch("[0-9a-f]{64}", self.digest)
            or not {SWEEPER, PUBLISHER, "api"}.issubset(self.workers)
            or self.workers.intersection(self.stateless)
        ):
            raise ValueError("Incomplete recovery package")

    def require_routes(self, inventory: SwitchInventory) -> str:
        if {name for name, _, _ in inventory.routes} != self.workers:
            raise ValueError("Incomplete worker inventory")
        if len(inventory.streams) != 1:
            raise ValueError("Expected a single recovery stream")
        ((stream, consumer),) = inventory.streams
        if consumer[0] != PUBLISHER:
            raise ValueError("Invalid recovery stream consumer")
        if self.binding and (
            stream != self.binding.stream
            or self.binding.workers != self.workers
            or any(
                (table, epoch) != (self.binding.table, self.binding.generation)
                for _, table, epoch in inventory.routes
            )
        ):
            raise ValueError("Unexpected rehearsal routes")
        return stream
