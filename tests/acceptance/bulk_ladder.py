from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from statistics import quantiles

from tests.integration.batch_traffic import throughput

LEVELS = (100, 500, 1000, 5000, 10000)
MINIMUM_SAMPLES = 20


@dataclass(frozen=True, slots=True)
class BulkStep:
    rows: int
    started: datetime
    finished: datetime
    authorized: int
    receipts: int
    outstanding: int
    errors: int
    isolated: bool
    checkout_ms: tuple[float, ...]

    def verified_rate(self) -> float:
        if self.rows != self.authorized or self.receipts != self.rows:
            raise ValueError("Incomplete or duplicate receipts")
        if self.outstanding != 0 or self.errors != 0 or not self.isolated:
            raise ValueError("Unsafe escalation")
        if len(self.checkout_ms) < MINIMUM_SAMPLES or not all(
            isfinite(sample) and sample > 0 for sample in self.checkout_ms
        ):
            raise ValueError("Insufficient checkout evidence")
        if quantiles(self.checkout_ms, n=100, method="inclusive")[94] >= 1000:
            raise ValueError("Checkout latency exceeded")
        return throughput(self.started, self.finished, self.rows)


def next_level(steps: tuple[BulkStep, ...]) -> int | None:
    if tuple(step.rows for step in steps) != LEVELS[: len(steps)]:
        raise ValueError("Invalid load sequence")
    if any(
        earlier.finished > later.started for earlier, later in zip(steps, steps[1:], strict=False)
    ):
        raise ValueError("Overlapping load windows")
    tuple(map(BulkStep.verified_rate, steps))
    return next(iter(LEVELS[len(steps) :]), None)
