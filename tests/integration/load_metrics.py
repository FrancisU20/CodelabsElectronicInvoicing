from dataclasses import dataclass
from math import isfinite
from statistics import quantiles

from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.application.batch_counters import SHARDS
from invoicing.application.batch_schedule import CHECK_INTERVAL
from invoicing.application.dispatch.dispatch_settings import CERTIFICATION_LIMITS, RECEIVE_OPERATION
from tests.integration.load_cost import manifest_puts


@dataclass(frozen=True)
class LoadMetrics:
    run: str
    cold_starts: int
    restarted_at: int
    sts_seconds: list[int]
    ssm_seconds: list[int]
    soap_seconds: dict[str, list[list[int]]]
    importer_offsets: list[int]
    registered_bulk: list[int]
    catalog_pins: int
    origin_puts: int
    retained: bool
    put_price_per_thousand: float

    def measure(self, size: int, cashier_ms: list[float]) -> dict[str, float]:
        assert self.cold_starts > 0 and self.restarted_at == size // 2
        assert self.registered_bulk and sum(self.registered_bulk) >= size
        assert self.sts_seconds and self.ssm_seconds, "Signer sources unavailable"
        self._cold_budget(self.sts_seconds, 600)
        self._cold_budget(self.ssm_seconds, 40)

        assert len(cashier_ms) >= 20 and all(isfinite(value) and value > 0 for value in cashier_ms)
        latency = quantiles(cashier_ms, n=100, method="inclusive")[94]
        assert latency < 1000
        assert len(self.importer_offsets) >= 2
        print({"manifestOffsets": self.importer_offsets})
        return {
            **self._throughput(size),
            **self._cost(size),
            "stsPeak": max(self.sts_seconds, default=-1),
            "ssmPeak": max(self.ssm_seconds, default=-1),
            "cashierP95Ms": latency,
            "manifestStarts": len(self.importer_offsets),
            "manifestRereads": len(self.importer_offsets) - 1,
            "peakRegisteredBulk": max(self.registered_bulk),
            "counterPartitions": SHARDS,
            "reviewSeconds": CHECK_INTERVAL.total_seconds(),
        }

    def _cold_budget(self, seconds: list[int], limit: int) -> None:
        assert len(seconds) == len(self.registered_bulk)
        assert 0 < max(seconds) <= limit and min(seconds) >= 0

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
            assert len(samples) == len(self.registered_bulk)
            assert all(
                sample[5] <= sample[4] <= sample[3] and sample[2] <= sample[0] for sample in samples
            )
            assert sum(sample[5] for sample in samples) >= size
            assert all(
                len(sample) == len(caps)
                and all(0 <= value <= cap for value, cap in zip(sample, caps, strict=True))
                for sample in samples
            )
            names = (
                "environmentSlots",
                "issuerSlots",
                "bulkEligibleSlotsOccupied",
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
        expected = manifest_puts(size, self.catalog_pins)
        assert self.origin_puts >= 6 * size + 4 and self.retained
        assert 0 < self.put_price_per_thousand < float("inf")
        return {
            "modelledTagAndRetentionRequests": 3,
            "expectedPuts": expected,
            "extraPuts": self.origin_puts - expected,
            "budgetPutUsdPerThousand": expected * self.put_price_per_thousand / size,
            "actualPutUsdPerThousand": self.origin_puts * self.put_price_per_thousand / size,
        }
