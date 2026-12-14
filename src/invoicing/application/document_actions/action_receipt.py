from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class ActionReceipt:
    reference: str
    revision: int
    replay: bool
    nominal_deadline: date | None = None
    deadline_warning: bool = False
