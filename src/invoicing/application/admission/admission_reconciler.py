from invoicing.application.admission.admission_activator import AdmissionActivator
from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import admission_key_from_state
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.manifest_admission import ManifestAdmission
from invoicing.application.due_index import epoch_ms
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

AFTER_ABANDONMENT_DECISION = FaultPoint("admission.after_abandonment_decision")


class AdmissionReconciler:
    def __init__(
        self,
        state: StateStore,
        objects: ObjectStore,
        clock: Clock,
        faults: FaultInjector,
        *,
        observer: TransitionObserver,
    ) -> None:
        self._state = AdmissionState(state, observer)
        self._manifests = ManifestAdmission(objects, clock, faults)
        self._journal = AdmissionJournal(objects)
        self._activator = AdmissionActivator(self._state, self._journal, faults)
        self._clock = clock
        self._faults = faults

    def reconcile(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        admission_key = admission_key_from_state(key)
        if (
            admission_key is None
            or (pending := self._state.pending(admission_key, environment)) is None
        ):
            return False
        if pending.due_at is None or pending.due_at > epoch_ms(self._clock.now()):
            return False
        try:
            abandoned = AdmissionDecision(DecisionOutcome.ABANDONED)
            observed = self._journal.record(pending.target, admission_key, abandoned)
            if observed.outcome == DecisionOutcome.COMMITTED:
                return self._activator.activate_pending(pending, observed)
            if observed.outcome != DecisionOutcome.ABANDONED:
                return False
            if observed is abandoned:
                self._faults.hit(AFTER_ABANDONMENT_DECISION)
            if pending.batch:
                self._manifests.abandon(self._journal, pending)
            self._state.abandon(pending)
        except (PreconditionFailed, WriteConflict):
            return False
        return True
