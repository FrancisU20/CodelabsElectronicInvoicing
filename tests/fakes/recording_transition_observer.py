from enum import StrEnum


class RecordingTransitionObserver:
    def __init__(self) -> None:
        self.metrics: list[str] = []
        self.late_regressions: list[tuple[StrEnum, StrEnum]] = []

    def increment(self, metric: str) -> None:
        self.metrics.append(metric)

    def record_late_regression(self, current: StrEnum, target: StrEnum) -> None:
        self.late_regressions.append((current, target))
