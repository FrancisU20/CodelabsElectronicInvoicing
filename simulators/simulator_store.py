from typing import Protocol

from simulators.simulator_record import SimulatorRecord


class SimulatorStore(Protocol):
    def read(self, partition: str, sort_key: str) -> SimulatorRecord | None: ...

    def write(self, record: SimulatorRecord, *, unique: bool = False) -> bool: ...

    def records(self, partition: str, prefix: str) -> tuple[SimulatorRecord, ...]: ...
