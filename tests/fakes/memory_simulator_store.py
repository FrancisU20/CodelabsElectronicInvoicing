from simulators.simulator_record import SimulatorRecord


class MemorySimulatorStore:
    def __init__(self) -> None:
        self._records: dict[tuple[str, str], SimulatorRecord] = {}

    def read(self, partition: str, sort_key: str) -> SimulatorRecord | None:
        return self._records.get((partition, sort_key))

    def write(self, record: SimulatorRecord, *, unique: bool = False) -> bool:
        key = (record.partition, record.sort_key)
        if unique and key in self._records:
            return False
        self._records[key] = record
        return True

    def records(self, partition: str, prefix: str) -> tuple[SimulatorRecord, ...]:
        return tuple(
            record
            for record in self._records.values()
            if record.partition == partition and record.sort_key.startswith(prefix)
        )
