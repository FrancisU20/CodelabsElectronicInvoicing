from concurrent.futures import ThreadPoolExecutor
from json import dumps
from pathlib import Path
from sched import scheduler
from time import time

from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.application.dispatch.dispatch_settings import (
    CERTIFICATION_LIMITS,
    RECEIVE_OPERATION,
    DispatchSettings,
)
from invoicing.application.dispatch.soap_limiter import BULK_CALLS, CALLS, HOLDER, LEASE
from invoicing.ports.state.state_range import StateRange
from tests.integration.dev_batch import DevBatch

OPERATIONS = (RECEIVE_OPERATION, AUTHORIZE_OPERATION)


def _read(dev: DevBatch, partition: str, prefix: str) -> list[tuple[str, int, int]]:
    page = dev.store.query_strong(StateRange(partition, prefix, prefix + "~"), limit=32)
    if page.next_sort_key:
        raise ValueError("Incomplete limiter sample")

    def number(value: object) -> int:
        if type(value) is not int:
            raise ValueError("Malformed limiter sample")
        return value

    return [
        (
            entry.key.sort_key,
            number(entry.attributes.get(CALLS, 0)),
            number(entry.attributes.get(BULK_CALLS, 0)),
        )
        for entry in page.items
    ]


def _slots(dev: DevBatch, partition: str, instant: int) -> set[int]:
    page = dev.store.query_strong(StateRange(partition, "SLOT#", "SLOT#~"), limit=32)
    if page.next_sort_key:
        raise ValueError("Incomplete slots")
    return {
        int(entry.key.sort_key.split("#")[-1])
        for entry in page.items
        if entry.attributes.get(HOLDER)
        and isinstance(expiry := entry.attributes.get(LEASE), int)
        and expiry > instant
    }


def _snapshot(
    dev: DevBatch, operation: str, second: int, limits: DispatchSettings = CERTIFICATION_LIMITS
) -> list[int]:
    environment = f"SOAP_LIMIT#{dev.scope.environment}#{operation}"
    issuer = f"{environment}#ISSUER#{dev.scope.issuer_id}"
    instant = int(time() * 1000)
    active = _slots(dev, environment, instant)
    own = _slots(dev, issuer, instant)
    capacity = limits.environment_slots - limits.reserved_slots
    global_counts = [
        row
        for shard in range(limits.shards)
        for row in _read(dev, environment, f"SHARD#{shard}#{second}")
    ]
    local_counts = _read(dev, issuer, f"WINDOW#{second}")
    return [
        len(active),
        len(own),
        len(active.intersection(range(capacity))),
        sum(row[1] for row in global_counts),
        sum(row[1] for row in local_counts),
        sum(row[2] for row in global_counts),
    ]


def sample(dev: DevBatch, output: Path, duration: int) -> None:
    if duration <= 0:
        raise ValueError("Positive sampling duration required")
    timeline = scheduler(time)
    start = int(time()) + 2
    with ThreadPoolExecutor(max_workers=2) as pool, output.open("x") as stream:

        def capture(second: int) -> None:
            if int(time()) != second + 1:
                raise ValueError("Missed sampling interval")
            series = pool.map(lambda operation: _snapshot(dev, operation, second), OPERATIONS)
            values = dict(zip(OPERATIONS, series, strict=True))
            stream.write(dumps({"run": dev.run, "second": second, "samples": values}) + "\n")
            stream.flush()
            if second + 1 < start + duration:
                timeline.enterabs(second + 2, 1, capture, (second + 1,))

        timeline.enterabs(start + 1, 1, capture, (start,))
        timeline.run()
