from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AlarmOrigin:
    system: str
    environment: str
