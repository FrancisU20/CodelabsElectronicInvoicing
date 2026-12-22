from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ConsoleLinks:
    review: str
    details: str
    details_label: str = "Ver registros"
