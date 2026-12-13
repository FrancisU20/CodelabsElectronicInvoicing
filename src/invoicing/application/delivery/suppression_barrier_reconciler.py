from datetime import timedelta

from invoicing.application.delivery.suppression_replay import SuppressionReplay
from invoicing.application.delivery.suppression_store import BARRIER_RECHECK, PENDING_BARRIER
from invoicing.application.due_index import DUE_ATTRIBUTES, DUE_TIME, epoch_ms
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateStore

REVIEW_AFTER = timedelta(hours=24)
STALE_BARRIER_METRIC = "SUPPRESSION_BARRIER_STALE"


class SuppressionBarrierReconciler:
    def __init__(
        self,
        store: StateStore,
        objects: ObjectStore,
        replay: SuppressionReplay,
        *,
        clock: Clock,
        observer: TransitionObserver,
    ) -> None:
        self._store = store
        self._objects = objects
        self._replay = replay
        self._clock = clock
        self._observer = observer

    def reconcile(self, key: StateKey) -> bool:
        if not key.partition_key.startswith("SUPPRESSION#"):
            return False
        item = self._store.get_strong(key)
        if item is None or item.attributes.get("state") != PENDING_BARRIER:
            return False
        due = item.attributes.get(DUE_TIME)
        now = self._clock.now()
        if type(due) is not int or due > epoch_ms(now):
            return False
        match item.attributes:
            case {"evidenceKey": str(path), "eventId": str(event), "createdAt": int(created)}:
                stored = self._objects.get(path)
                if stored is not None:
                    return self._replay.apply(stored.reference)
                escalated = created <= epoch_ms(now - REVIEW_AFTER)
                guard = StateCondition(
                    equal={"state": PENDING_BARRIER, "eventId": event, DUE_TIME: due}
                )
                changes = (
                    StateChanges(assign={"manualReviewAt": epoch_ms(now)}, remove=DUE_ATTRIBUTES)
                    if escalated
                    else StateChanges(assign={DUE_TIME: epoch_ms(now + BARRIER_RECHECK)})
                )
                self._store.transact((StatePatch(key, changes, (guard,)),))
                if escalated:
                    self._observer.increment(STALE_BARRIER_METRIC)
                return False
            case _:
                raise ValueError("Invalid suppression barrier")
