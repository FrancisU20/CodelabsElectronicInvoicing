from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StateKey:
    partition_key: str
    sort_key: str
