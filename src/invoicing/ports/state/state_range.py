from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StateRange:
    partition_key: str
    lower_sort_key: str
    upper_sort_key: str
    equal: tuple[str, str] | None = None
