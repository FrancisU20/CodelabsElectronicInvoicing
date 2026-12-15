from dataclasses import dataclass
from itertools import pairwise
from math import isfinite
from statistics import quantiles

from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.application.batches.batch_counters import SHARDS
from invoicing.application.batches.batch_lifecycle import CHECK_INTERVAL
from invoicing.application.dispatch.dispatch_settings import CERTIFICATION_LIMITS, RECEIVE_OPERATION


@dataclass(frozen=True)
class LoadMetrics:
    run: str
    cold_starts: int
    restarted_at: int
    sts_seconds: list[int]
    ssm_seconds: list[int]
    soap_seconds: dict[str, list[list[int]]]
    importer_offsets: list[int]
    anchor_reads: list[int]
    review_times_s: list[int]
    head_attempts: int
    head_conflicts: int
    catalog_pins: int
    origin_puts: int
    retention_writes: int
    cost_usd: float
    put_price_per_thousand: float

    def measure(self, size: int, cashier_ms: list[float]) -> dict[str, float]:
        assert self.cold_starts > 0 and self.restarted_at == size // 2
        assert 0 < max(self.sts_seconds) <= 600 and min(self.sts_seconds) >= 0
        assert 0 < max(self.ssm_seconds) <= 40 and min(self.ssm_seconds) >= 0
        assert len(cashier_ms) >= 20 and all(isfinite(value) and value > 0 for value in cashier_ms)
        latency = quantiles(cashier_ms, n=100, method="inclusive")[94]
        assert latency < 1000
        assert len(self.importer_offsets) >= 2 and set(self.importer_offsets) == {0}
        assert len(self.anchor_reads) == size and min(self.anchor_reads) >= 1
        intervals = [end - start for start, end in pairwise(self.review_times_s)]
        assert intervals and min(intervals) >= CHECK_INTERVAL.total_seconds()
        assert self.head_attempts >= size and 0 <= self.head_conflicts < self.head_attempts
        return {
            **self._throughput(size),
            **self._cost(size),
            "stsPeak": max(self.sts_seconds),
            "ssmPeak": max(self.ssm_seconds),
            "cashierP95Ms": latency,
            "manifestStarts": len(self.importer_offsets),
            "manifestRereads": len(self.importer_offsets) - 1,
            "anchorReadsPerSignature": sum(self.anchor_reads) / size,
            "headContention": self.head_conflicts / self.head_attempts,
            "counterPartitions": SHARDS,
            "maxObservedReviewSeconds": max(intervals),
            "reviewSeconds": CHECK_INTERVAL.total_seconds(),
        }

    def _throughput(self, size: int) -> dict[str, float]:
        limits = CERTIFICATION_LIMITS
        caps = (
            limits.environment_slots,
            limits.issuer_slots,
            limits.environment_slots - limits.reserved_slots,
            limits.environment_rate,
            limits.issuer_rate,
            limits.environment_rate - limits.reserved_rate,
        )

        def peaks(operation: str) -> dict[str, float]:
            samples = self.soap_seconds[operation]
            assert sum(sample[5] for sample in samples) >= size
            assert all(
                len(sample) == len(caps)
                and all(0 <= value <= cap for value, cap in zip(sample, caps, strict=True))
                for sample in samples
            )
            names = (
                "environmentSlots",
                "issuerSlots",
                "bulkSlots",
                "environmentRate",
                "issuerRate",
                "bulkRate",
            )
            return {
                f"{operation}.{name}": max(sample[index] for sample in samples)
                for index, name in enumerate(names)
            }

        return {**peaks(RECEIVE_OPERATION), **peaks(AUTHORIZE_OPERATION)}

    def _cost(self, size: int) -> dict[str, float]:
        assert self.catalog_pins in (0, 1, 2)
        expected = (13 + self.catalog_pins) * size + 4
        assert self.origin_puts > 0 and self.retention_writes == 2
        assert 0 < self.put_price_per_thousand < float("inf") and 0 < self.cost_usd < float("inf")
        return {
            "usdPerThousand": 1000 * self.cost_usd / size,
            "expectedPuts": expected,
            "extraPuts": self.origin_puts - expected,
            "budgetPutUsdPerThousand": expected * self.put_price_per_thousand / size,
            "actualPutUsdPerThousand": self.origin_puts * self.put_price_per_thousand / size,
        }
