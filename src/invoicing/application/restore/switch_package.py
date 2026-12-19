from dataclasses import dataclass
from re import fullmatch

from invoicing.application.restore.switch_inventory import SWEEPER, SwitchInventory

PUBLISHER = "outbox-publisher"


@dataclass(frozen=True, slots=True)
class SwitchPackage:
    digest: str
    workers: frozenset[str]
    stateless: frozenset[str]

    def __post_init__(self) -> None:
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
        return stream
