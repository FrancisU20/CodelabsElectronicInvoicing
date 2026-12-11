from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from invoicing.application.delivery.email_reputation_keys import (
    reputation_partition,
    suspension_key,
)
from invoicing.application.delivery.reputation_epoch import ReputationEpoch
from invoicing.application.delivery.reputation_signal import ReputationSignal
from invoicing.application.delivery.reputation_totals import ReputationTotals
from invoicing.application.document_effects import ABSENT
from invoicing.application.due_index import epoch_ms
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

BEFORE_REPUTATION_COUNT = FaultPoint("mail.before_reputation_count")
AFTER_REPUTATION_COUNT = FaultPoint("mail.after_reputation_count")
ISSUER_EMAIL_SUSPENDED = "IssuerEmailSuspended"
WINDOW_DAYS = 30
RESET = "RESET"


class MailReputation:
    def __init__(
        self,
        store: StateStore,
        environment: FiscalEnvironment,
        clock: Clock,
        metric: Callable[[str], None],
        faults: FaultInjector,
    ) -> None:
        self._store = store
        self._environment = environment
        self._clock = clock
        self._metric = metric
        self._faults = faults

    def record(
        self,
        issuer_id: str,
        attempt_id: str,
        started: datetime,
        status: DeliveryStatus,
        *,
        legacy: bool = False,
    ) -> None:
        signals = ReputationSignal.for_status(status)
        if not signals:
            return
        reset = StateKey(reputation_partition(self._environment, issuer_id), RESET)
        epoch = ReputationEpoch.read(self._store.get_strong(reset))
        if epoch_ms(started) < epoch.since or legacy and epoch.number:
            return
        marker = StateKey(f"REPUTATION_ATTEMPT#{self._environment}#{attempt_id}", "STATE")
        cohort = started.astimezone(UTC).date().isoformat()
        self._count(marker, reset, epoch, cohort, signals)
        if len(signals) > 1:
            self._evaluate(issuer_id, reset, epoch)

    def _count(
        self,
        marker: StateKey,
        reset: StateKey,
        epoch: ReputationEpoch,
        cohort: str,
        signals: tuple[ReputationSignal, ...],
    ) -> None:
        row = self._store.get_strong(marker)
        attributes = row.attributes if row else {}
        cohort = str(attributes.get("cohort", cohort))
        missing = tuple(signal for signal in signals if signal not in attributes)
        if not missing or attributes.get("epoch", epoch.number) != epoch.number:
            return
        counter = StateKey(reset.partition_key, f"E#{epoch.number}#DAY#{cohort}")
        self._faults.hit(BEFORE_REPUTATION_COUNT)
        try:
            self._store.transact(
                (
                    StateCheck(reset, (epoch.condition,)),
                    StatePatch(
                        marker,
                        StateChanges(
                            assign={
                                "epoch": epoch.number,
                                "cohort": cohort,
                                **{signal: True for signal in missing},
                            }
                        ),
                        (StateCondition(absent=frozenset(missing)),),
                    ),
                    StatePatch(
                        counter, StateChanges(increment={signal.counter: 1 for signal in missing})
                    ),
                )
            )
        except PreconditionFailed:
            self._check_count_conflict(marker, reset, epoch, signals)
            return
        self._faults.hit(AFTER_REPUTATION_COUNT)

    def _check_count_conflict(
        self,
        marker: StateKey,
        reset: StateKey,
        epoch: ReputationEpoch,
        signals: tuple[ReputationSignal, ...],
    ) -> None:
        if ReputationEpoch.read(self._store.get_strong(reset)) != epoch:
            return
        row = self._store.get_strong(marker)
        if row is None or any(signal not in row.attributes for signal in signals):
            raise WriteConflict("Concurrent reputation signals need replay")

    def _evaluate(self, issuer_id: str, reset: StateKey, epoch: ReputationEpoch) -> None:
        now = self._clock.now()
        today = now.astimezone(UTC).date()
        start = today - timedelta(days=WINDOW_DAYS - 1)
        prefix = f"E#{epoch.number}#DAY#"
        key_range = StateRange(reset.partition_key, f"{prefix}{start}", f"{prefix}{today}")
        totals = ReputationTotals.sum(self._store.query_strong(key_range, limit=WINDOW_DAYS).items)
        if (reason := totals.reason) is None:
            return
        suspension = StateItem(
            suspension_key(issuer_id),
            {
                "suspendedAt": epoch_ms(now),
                "reason": reason,
                "epoch": epoch.number,
                "sends": totals.sends,
                "bounces": totals.bounces,
                "complaints": totals.complaints,
            },
        )
        try:
            self._store.transact(
                (
                    StateCheck(reset, (epoch.condition,)),
                    StatePut(suspension, (ABSENT,)),
                )
            )
        except PreconditionFailed:
            return
        self._metric(ISSUER_EMAIL_SUSPENDED)

    def reactivate(self, issuer_id: str, reason: str) -> bool:
        if not reason.strip() or not issuer_id.strip():
            raise ValueError("Issuer and operational reason are required")
        key = suspension_key(issuer_id)
        suspension = self._store.get_strong(key)
        if suspension is None:
            return False
        epoch = suspension.attributes.get("epoch")
        if type(epoch) is not int:
            raise ValueError("Invalid suspension epoch")
        partition = reputation_partition(self._environment, issuer_id)
        now = epoch_ms(self._clock.now())
        self._store.transact(
            (
                StateDelete(key, (StateCondition(equal={"epoch": epoch}),)),
                StatePut(
                    StateItem(StateKey(partition, RESET), {"epoch": epoch + 1, "since": now}),
                    (ReputationEpoch(epoch).condition,),
                ),
                StatePut(
                    StateItem(
                        StateKey(partition, f"AUDIT#REACTIVATE#{epoch + 1}"),
                        {
                            "operation": "REACTIVATE",
                            "issuerId": issuer_id,
                            "at": now,
                            "reason": reason,
                        },
                    ),
                    (ABSENT,),
                ),
            )
        )
        return True
