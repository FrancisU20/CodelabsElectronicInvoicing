from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from statistics import quantiles

from tests.integration.batch_traffic import throughput

LEVELS = (100, 500, 1000, 5000, 10000)
MINIMUM_SAMPLES = 20
MAX_AMPLIFICATION = 1.25
MINIMUM_RATE_ROWS = 1000
MAX_REDRIVE_RATIO = 0.05
MINIMUM_EFFICIENCY = 0.8
MAX_CONFLICTS_PER_THOUSAND = 300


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

    bulk_sent: int
    bulk_deleted: int
    redrives: int
    dlq_messages: int
    reconciler_throttles: int
    feed_appends: int
    feed_conflicts: int
    receptions_per_second: float
    configured_rate: float

    @property
    def conflicts_per_thousand(self) -> float:
        return self.feed_conflicts * 1000 / self.feed_appends

    def verify_pressure(self, baseline: "BulkStep") -> None:
        self.verified_rate()
        if (
            self.bulk_sent * baseline.authorized
            > MAX_AMPLIFICATION * baseline.bulk_sent * self.authorized
        ):
            raise ValueError("Excessive queue amplification")
        if self.conflicts_per_thousand > MAX_CONFLICTS_PER_THOUSAND:
            raise ValueError("Excessive feed contention")
        if self.rows >= MINIMUM_RATE_ROWS:
            if self.redrives > MAX_REDRIVE_RATIO * self.authorized:
                raise ValueError("Excessive redrives")
            if self.receptions_per_second / self.configured_rate < MINIMUM_EFFICIENCY:
                raise ValueError("Insufficient reception efficiency")

    def verified_rate(self) -> float:
        if self.dlq_messages != 0 or self.reconciler_throttles != 0:
            raise ValueError("Load failures")
        if not all(
            isfinite(rate) and rate > 0
            for rate in (self.configured_rate, self.receptions_per_second)
        ):
            raise ValueError("Invalid rate evidence")
        if (
            min(self.bulk_sent, self.bulk_deleted, self.feed_appends) <= 0
            or min(self.redrives, self.feed_conflicts) < 0
        ):
            raise ValueError("Invalid pressure evidence")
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
    tuple(map(lambda step: step.verify_pressure(steps[0]), steps))
    return next(iter(LEVELS[len(steps) :]), None)
