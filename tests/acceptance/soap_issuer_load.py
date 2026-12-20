from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta

from invoicing.application.dispatch.dispatch_permit import DispatchPermit
from invoicing.application.dispatch.dispatch_settings import CERTIFICATION_LIMITS
from invoicing.application.due_index import epoch_ms
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from tests.unit.test_soap_limiter import LimiterRig


@dataclass
class Contention:
    issuers: tuple[str, ...]
    rig: LimiterRig = field(default_factory=lambda: LimiterRig(CERTIFICATION_LIMITS))
    pending: dict[str, DispatchPermit] = field(default_factory=dict)
    grants: Counter[str] = field(default_factory=Counter)
    deferred: Counter[str] = field(default_factory=Counter)
    first: dict[str, int] = field(default_factory=dict)
    last: dict[str, int] = field(default_factory=dict)

    retry: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.rig.state.isolate_bulk = True

    def take(self, permit: DispatchPermit) -> bool:
        lease = self.rig.limiter.acquire(permit)
        if lease is None:
            return False
        self.rig.limiter.release(permit, lease)
        return True

    def request(self, issuer: str, second: int, *, paced: bool = False) -> bool:
        if self.retry.get(issuer, 0) > epoch_ms(self.rig.clock.now()):
            return False
        if issuer not in self.pending:
            identifier = f"{issuer}-{self.grants[issuer]}"
            self.pending[issuer] = self.rig.ready(identifier, issuer, DispatchLane.BULK)
        if not self.take(self.pending[issuer]):
            self.deferred[issuer] += 1
            if paced:
                retry_at = self.rig.limiter.retry_at(self.pending[issuer])
                assert retry_at is not None
                self.retry[issuer] = retry_at
            return False
        self.first.setdefault(issuer, second)
        self.last[issuer] = second
        self.grants[issuer] += 1
        del self.pending[issuer]
        return True

    def window(
        self, second: int, order: tuple[str, ...], rows: dict[str, int], *, paced: bool
    ) -> None:
        ready = (issuer for issuer in order if self.grants[issuer] < rows[issuer])
        granted = sum(self.request(issuer, second, paced=paced) for issuer in ready)
        assert granted == CERTIFICATION_LIMITS.environment_rate - CERTIFICATION_LIMITS.reserved_rate
        cashier = self.rig.ready(f"cash-{second}", self.issuers[second % len(self.issuers)])
        assert self.take(cashier)
        self.rig.clock.advance(timedelta(seconds=1))


def compete(rows: dict[str, int], *, rotate: bool, paced: bool = False) -> None:
    issuers = tuple(rows)
    contention = Contention(issuers)
    windows = sum(rows.values())

    def measure(second: int) -> None:
        offset = second % len(issuers) if rotate else 0
        contention.window(second, issuers[offset:] + issuers[:offset], rows, paced=paced)

    tuple(map(measure, range(windows)))
    assert not contention.pending and dict(contention.grants) == rows
    assert max(contention.first.values()) < len(issuers)
    print(
        f"rotate={rotate} paced={paced} bulk={contention.grants.total()} cash={windows} "
        f"deferred={contention.deferred.total()}"
    )

    def report(issuer: str) -> None:
        print(
            f"{issuer} first_s={contention.first[issuer]} last_s={contention.last[issuer]} "
            f"deferred={contention.deferred[issuer]}"
        )

    tuple(map(report, issuers))
