from invoicing.application.admission.admission_records import (
    admission_state_key,
    batch_header_key,
    document_header_key,
)
from invoicing.application.admission.admission_writes import change
from invoicing.application.admission.batch_capacity import adjust
from invoicing.application.admission.correction_reservation import abandon_correction
from invoicing.application.admission.credit_release import release_credit
from invoicing.application.admission.pending_admission import PendingAdmission
from invoicing.application.due_index import DUE_ATTRIBUTES, DUE_TIME
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_store import StateOperation, StateStore


def abandonment_writes(
    pending: PendingAdmission, store: StateStore, observer: TransitionObserver, superseded: bool
) -> tuple[StateOperation, ...]:
    final = AdmissionRecordState.SUPERSEDED if superseded else AdmissionRecordState.ABANDONED
    key, identifier = pending.admission_key, pending.document_id
    terminal = AdmissionRecordState.apply(Transition(AdmissionRecordState.PENDING, final), observer)
    admission = change(
        admission_state_key(key),
        {"state": terminal},
        {
            "state": AdmissionRecordState.PENDING,
            "resourceId": identifier,
            DUE_TIME: pending.due_at,
        },
        remove=DUE_ATTRIBUTES,
    )
    reference = StateDelete(
        pending.reservation_key,
        (
            StateCondition(
                equal={
                    "state": ReservationState.RESERVED,
                    "ownerAdmissionKey": key,
                    "resourceId": identifier,
                }
            ),
        ),
    )
    return admission, reference, *_abandon_resource(pending, store, observer)


def _abandon_resource(
    pending: PendingAdmission, store: StateStore, observer: TransitionObserver
) -> tuple[StateOperation, ...]:
    if pending.correction is not None:
        return (abandon_correction(pending.correction, pending.admission_key, pending.target),)
    fiscal_abandoned = FiscalStatus.apply(
        Transition(
            FiscalStatus.ADMISSION_PENDING,
            FiscalStatus.ABANDONED,
            TransitionCause.ADMISSION_DECIDED,
        ),
        observer,
    )
    header_key = batch_header_key if pending.batch else document_header_key
    header = change(
        header_key(pending.document_id),
        {"fiscalStatus": fiscal_abandoned},
        {
            "admissionKey": pending.admission_key,
            "fiscalStatus": FiscalStatus.ADMISSION_PENDING,
        },
    )
    if pending.batch and store.isolate_bulk:
        stored = store.get_strong(header.key)
        rows = stored.attributes.get("rowCount") if stored else None
        if type(rows) is not int or rows < 1:
            raise ValueError("Invalid batch reservation")
        return header, adjust(pending.target, rows=-rows, batches=-1)
    if pending.batch:
        return (header,)
    return header, *release_credit(
        store.get_strong(document_header_key(pending.document_id)), pending.target
    )
