from collections.abc import Callable
from logging import getLogger

from invoicing.application.admission.admission_reconciler import AdmissionReconciler
from invoicing.application.admission.admission_records import (
    BATCH_PREFIX,
    DOCUMENT_PREFIX,
    admission_key_from_state,
)
from invoicing.application.batches.batch_lifecycle import BatchLifecycle
from invoicing.application.dispatch.rejection_monitor import CORRECTION_DEADLINE, RejectionMonitor
from invoicing.application.document_actions.action_admission import ActionAdmission
from invoicing.application.due_index import epoch_ms
from invoicing.application.feed.feed_projector import FeedProjector
from invoicing.application.feed.pending_feed import pending_target
from invoicing.application.outbox.outbox_intent import INTENT_PREFIX
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.reconcile_failure import isolate_record
from invoicing.domain.dispatch.dispatch_lane import DispatchLane, lane_for
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore

LOGGER = getLogger(__name__)


class DueReconciler:
    def __init__(
        self,
        store: StateStore,
        admissions: AdmissionReconciler,
        outbox: OutboxPublisher,
        clock: Clock,
        *,
        observer: TransitionObserver | None = None,
        suppressions: Callable[[StateKey], bool] | None = None,
        document_actions: ActionAdmission | None = None,
        rejections: RejectionMonitor | None = None,
        batches: BatchLifecycle | None = None,
    ) -> None:
        self._observer = observer
        self._store = store
        self._admissions = admissions
        self._outbox = outbox
        self._clock = clock
        self._suppressions = suppressions
        self._document_actions = document_actions
        self._rejections = rejections
        self._batches = batches

    def reconcile_shard(
        self, environment: FiscalEnvironment, shard: str, cursor: DueCursor | None = None
    ) -> tuple[int, DueCursor | None]:
        page = self._store.query_due(shard, epoch_ms(self._clock.now()), cursor)
        return self.reconcile_page(environment, page.keys), page.cursor

    def reconcile_page(self, environment: FiscalEnvironment, keys: tuple[StateKey, ...]) -> int:
        ordered = sorted(keys, key=_bulk_candidate)
        return sum(self._reconcile_isolated(key, environment) for key in ordered)

    def _reconcile_isolated(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        return isolate_record(key, self._observer, lambda: self._reconcile(key, environment))

    def _reconcile(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        if pending_target(key, environment) is not None:
            return FeedProjector(self._store, self._clock).project(key, environment) > 0
        if (
            self._batches
            and key.partition_key.startswith(BATCH_PREFIX)
            and key.sort_key == "HEADER"
        ):
            return self._batches.reconcile(key, environment)
        if admission_key_from_state(key) is not None:
            if self._document_actions is not None and self._document_actions.reconcile(
                key, environment
            ):
                return True
            return self._admissions.reconcile(key, environment)
        if key.sort_key.startswith(INTENT_PREFIX):
            return self._outbox.reconcile(key, environment)
        if key.partition_key.startswith("SUPPRESSION#") and self._suppressions is not None:
            return self._suppressions(key)
        if key.sort_key.startswith(CORRECTION_DEADLINE) and self._rejections is not None:
            return self._rejections.reconcile(key, environment)
        LOGGER.warning("unknown_due_record")
        return False


def _bulk_candidate(key: StateKey) -> bool:
    return key.sort_key.startswith(INTENT_PREFIX) and (
        key.partition_key.startswith(BATCH_PREFIX)
        or lane_for(key.partition_key.removeprefix(DOCUMENT_PREFIX), DispatchLane.INTERACTIVE)
        == DispatchLane.BULK
    )
