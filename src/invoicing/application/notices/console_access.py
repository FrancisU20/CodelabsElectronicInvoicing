from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ConsoleAccess:
    region: str
    gateway: str
    log_groups: tuple[str, ...]
