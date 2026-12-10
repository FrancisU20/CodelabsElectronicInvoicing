from enum import StrEnum
from typing import Protocol


class TransitionObserver(Protocol):
    def increment(self, metric: str) -> None: ...

    def record_late_regression(self, current: StrEnum, target: StrEnum) -> None: ...
