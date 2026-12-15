from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from json import dumps, loads
from statistics import quantiles
from time import perf_counter

from tests.acceptance.bulk_ladder import LEVELS
from tests.acceptance.test_invoice_admission import BODY, SCOPE, _client
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore

CONCURRENCY = 32


def measure(requests: int) -> None:
    if requests not in LEVELS:
        raise ValueError("Unsupported sample size")
    handler = _client(MemoryObjectStore(), MemoryStateStore(), MemoryFaultInjector())

    def admit(position: int) -> tuple[int, float]:
        body = dumps(
            {**loads(BODY), "externalId": f"test-{position}", "secuencial": f"{position:09d}"}
        )
        start = perf_counter()
        reply = handler.post(SCOPE, f"transport-{position}", body)
        return reply.status_code, perf_counter() - start

    start = perf_counter()
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as workers:
        samples = tuple(workers.map(admit, range(1, requests + 1)))
    elapsed = perf_counter() - start
    codes = Counter(status for status, _ in samples)
    latency = quantiles([duration for _, duration in samples], n=100, method="inclusive")[94]
    print(
        dumps(
            {
                "requests": requests,
                "maxWorkers": CONCURRENCY,
                "statuses": codes,
                "p95Ms": round(latency * 1000, 2),
                "callsPerSecond": round(requests / elapsed, 2),
            }
        )
    )
    if codes != {202: requests} or latency >= 1:
        raise ValueError("Admission pressure exceeded")


if __name__ == "__main__":
    tuple(map(measure, LEVELS))
