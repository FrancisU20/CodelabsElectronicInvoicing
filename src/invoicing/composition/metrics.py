from collections.abc import Callable
from enum import StrEnum
from time import perf_counter

from aws_lambda_powertools.metrics import MetricUnit, single_metric

METRIC_NAMESPACE = "Codelabs/Invoicing"


class Metrics:
    def __init__(self, environment: str) -> None:
        self._environment = environment

    def increment(self, metric: str) -> None:
        self.publish(metric, 1, MetricUnit.Count)

    def record_late_regression(self, current: StrEnum, target: StrEnum) -> None:
        self.increment("LateRegression")

    def timed[Reply](self, metric: str, action: Callable[[], Reply]) -> Reply:
        started = perf_counter()
        try:
            return action()
        finally:
            self.publish(metric, (perf_counter() - started) * 1_000, MetricUnit.Milliseconds)

    def publish(self, metric: str, value: float, unit: MetricUnit) -> None:
        with single_metric(
            name=metric,
            value=value,
            unit=unit,
            namespace=METRIC_NAMESPACE,
            default_dimensions={"Environment": self._environment},
        ):
            pass
