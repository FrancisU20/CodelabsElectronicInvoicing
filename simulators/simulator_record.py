from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SimulatorRecord:
    partition: str
    sort_key: str
    attributes: dict[str, str]
