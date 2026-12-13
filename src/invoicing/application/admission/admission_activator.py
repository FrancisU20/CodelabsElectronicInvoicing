from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import admission_key_from_state
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.pending_admission import PendingAdmission
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.write_conflict import WriteConflict

AFTER_ACTIVATION = FaultPoint("admission.after_activation")


class AdmissionActivator:
    def __init__(
        self, state: AdmissionState, journal: AdmissionJournal, faults: FaultInjector
    ) -> None:
        self._state = state
        self._journal = journal
        self._faults = faults

    def activate(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        admission_key = admission_key_from_state(key)
        if (
            admission_key is None
            or (pending := self._state.pending(admission_key, environment)) is None
        ):
            return False
        decision = self._journal.decision(pending.target, admission_key)
        if decision is None or decision.outcome != DecisionOutcome.COMMITTED:
            return False
        return self.activate_pending(pending, decision)

    def activate_pending(self, pending: PendingAdmission, decision: AdmissionDecision) -> bool:
        reservation = (
            self._state.reservation_for(pending.correction.reservation_key)
            if pending.correction is not None
            else self._state.reservation(pending.target, pending.external_id)
        )
        if (
            reservation is None
            or reservation.owner != pending.admission_key
            or reservation.document_id != pending.document_id
        ):
            return False
        return self.apply(pending.target, pending.external_id, reservation, decision)

    def apply(
        self,
        target: AdmissionTarget,
        external_id: str,
        identity: BusinessReservation,
        decision: AdmissionDecision,
    ) -> bool:
        if (
            decision.outcome != DecisionOutcome.COMMITTED
            or decision.decided_at is None
            or decision.document_id != identity.document_id
            or decision.digest != identity.digest
        ):
            raise AdmissionError(UNAVAILABLE)
        try:
            self._journal.mark_confirmed(target, identity.owner)
            payload = (
                self._journal.payload(target, identity.owner, identity.document_id)
                if identity.correction
                else None
            )
            activated = self._state.activate(
                target, external_id, identity, decision.decided_at, corrected_payload=payload
            )
        except (PreconditionFailed, WriteConflict):
            return False
        if activated:
            self._faults.hit(AFTER_ACTIVATION)
        return activated
