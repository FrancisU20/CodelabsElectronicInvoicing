from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from invoicing.application.restore.rehearsal_binding import REHEARSAL_PREFIX


@dataclass(frozen=True, slots=True)
class SimulatorNames:
    source: UUID
    run: UUID

    def __post_init__(self) -> None:
        if not self.source.int or not self.run.int or self.source == self.run:
            raise ValueError("Expected a distinct simulator run")

    @property
    def stack(self) -> str:
        return f"{REHEARSAL_PREFIX}{self.run.hex}-simulators"

    @property
    def receipts(self) -> str:
        return f"{REHEARSAL_PREFIX}{self.run.hex}-receipts"

    def function(self, channel: Literal["sri", "email"]) -> str:
        return f"{REHEARSAL_PREFIX}{self.run.hex}-sim-{channel}"
