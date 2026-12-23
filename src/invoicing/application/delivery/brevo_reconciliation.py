from collections.abc import Callable

from invoicing.application.delivery.brevo_credit_ledger import (
    BREVO_CREDITS,
    PROVIDER_LAG,
    RECONCILED_AT,
    RESERVATION_PARTITION,
    ledger_version,
    reservation_prefix,
    version_condition,
)
from invoicing.application.due_index import epoch_ms
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.brevo_balance import BrevoBalance
from invoicing.ports.services.brevo_balance_unavailable import BrevoBalanceUnavailable
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

AFTER_PROVIDER_BALANCE = FaultPoint("brevo.after_provider_balance")
RESERVATION_PAGE_SIZE = 500
BREVO_RECONCILE_SUCCEEDED = "BrevoReconcileSucceeded"


class BrevoReconciliation:
    def __init__(
        self,
        store: StateStore,
        clock: Clock,
        provider: BrevoBalance,
        metric: Callable[[str], None],
        faults: FaultInjector,
    ) -> None:
        self._store = store
        self._clock = clock
        self._provider = provider
        self._metric = metric
        self._faults = faults

    def run(self) -> None:
        version = ledger_version(self._store.get_strong(BREVO_CREDITS))
        instant = self._clock.now()
        provider_credits = self._provider.read()
        if isinstance(provider_credits, BrevoBalanceUnavailable):
            self._metric(provider_credits)
            return
        self._faults.hit(AFTER_PROVIDER_BALANCE)
        reservations = self._count(
            StateRange(
                RESERVATION_PARTITION,
                reservation_prefix(instant - PROVIDER_LAG),
                f"{reservation_prefix(instant)}~",
            )
        )
        try:
            self._store.transact(
                (
                    StatePatch(
                        BREVO_CREDITS,
                        StateChanges(
                            assign={
                                "remaining": max(0, provider_credits - reservations),
                                "providerCredits": provider_credits,
                                RECONCILED_AT: epoch_ms(instant),
                                "version": (version or 0) + 1,
                            }
                        ),
                        (version_condition(version),),
                    ),
                )
            )
        except (PreconditionFailed, WriteConflict):
            return
        self._metric(BREVO_RECONCILE_SUCCEEDED)

    def _count(self, key_range: StateRange, after: str | None = None) -> int:
        page = self._store.query_strong(key_range, limit=RESERVATION_PAGE_SIZE, after=after)
        if page.next_sort_key is None:
            return len(page.items)
        return len(page.items) + self._count(key_range, page.next_sort_key)
