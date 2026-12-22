from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ConsoleLinks:
    alarm: str
    logs: str
