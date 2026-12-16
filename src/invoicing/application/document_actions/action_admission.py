from dataclasses import replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_error import (
    ABANDONED,
    BUSINESS_CONFLICT,
    IN_PROGRESS,
    KEY_REUSED,
    NOT_FOUND,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import (
    admission_state_key,
    document_header_key,
)
from invoicing.application.admission.admission_service import (
    AFTER_ANCHOR,
    AFTER_COMMIT,
    AFTER_RESERVATION,
)
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.source_payload import SourcePayload
from invoicing.application.document_actions.action_kind import ActionKind
from invoicing.application.document_actions.action_receipt import ActionReceipt
from invoicing.application.document_actions.action_request import ActionRequest
from invoicing.application.document_actions.action_state import ActionState
from invoicing.application.document_actions.action_transaction import (
    abandon_operation,
    activate_operation,
    reserve_operation,
)
from invoicing.application.due_index import DUE_TIME, epoch_ms
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

ECUADOR = ZoneInfo("America/Guayaquil")


class ActionAdmission:
    def __init__(
        self,
        store: StateStore,
        objects: ObjectStore,
        clock: Clock,
        faults: FaultInjector,
        *,
        observer: TransitionObserver,
    ) -> None:
        self._store = store
        self._journal = AdmissionJournal(objects, clock)
        self._source = SourcePayload(store, self._journal, observer)
        self._clock = clock
        self._faults = faults

    def admit(self, request: ActionRequest) -> ActionReceipt:
        try:
            return self._admit(request)
        except (PreconditionFailed, WriteConflict):
            raise AdmissionError(IN_PROGRESS) from None

    def _admit(self, request: ActionRequest) -> ActionReceipt:
        target = request.scope.target
        anchor = self._journal.anchor(target, request.admission_key)
        if anchor is not None and anchor.digest != request.digest:
            raise AdmissionError(KEY_REUSED)
        if existing := self._store.get_strong(request.reservation):
            return self._resolve(request, ActionState.read(existing), replay=True)
        current = self._store.get_strong(document_header_key(request.document_id))
        if current is None:
            raise AdmissionError(NOT_FOUND)
        now = self._clock.now()
        payload = (
            _anchor_payload(current.attributes.get("revision"), request, now)
            if anchor is None
            else self._resume_payload(request)
        )
        operations = reserve_operation(request, current, payload, now)
        if request.kind is ActionKind.REDELIVERY:
            self._source.read(target, current, now)
        if anchor is None:
            self._journal.create_anchor(replace(request, payload=payload), request.document_id)
            self._faults.hit(AFTER_ANCHOR)
        try:
            self._store.transact(operations)
        except (PreconditionFailed, WriteConflict):
            existing = self._store.get_strong(request.reservation)
            if existing is not None:
                return self._resolve(request, ActionState.read(existing), replay=True)
            latest = self._store.get_strong(current.key)
            if latest is not None:
                reserve_operation(request, latest, payload, now)
            raise
        self._faults.hit(AFTER_RESERVATION)
        stored = self._store.get_strong(request.reservation)
        if stored is None:
            raise AdmissionError(UNAVAILABLE)
        return self._resolve(request, ActionState.read(stored), replay=False)

    def _resume_payload(self, request: ActionRequest) -> dict[str, JsonValue]:
        target = request.scope.target
        decision = self._journal.decision(target, request.admission_key)
        if decision is not None and decision.outcome is DecisionOutcome.ABANDONED:
            raise AdmissionError(ABANDONED)
        return self._journal.payload(target, request.admission_key, request.document_id)

    def _resolve(
        self,
        request: ActionRequest,
        state: ActionState,
        *,
        replay: bool,
    ) -> ActionReceipt:
        if state.target != request.scope.target or state.document_id != request.document_id:
            raise AdmissionError(NOT_FOUND)
        if state.digest != request.digest:
            raise AdmissionError(BUSINESS_CONFLICT)
        if state.status is not ReservationState.ACTIVE:
            if state.owner != request.admission_key:
                decision = self._journal.decision(state.target, state.owner)
                if decision is None or decision.outcome is not DecisionOutcome.COMMITTED:
                    raise AdmissionError(IN_PROGRESS)
            else:
                decision = self._journal.record(
                    state.target,
                    state.owner,
                    AdmissionDecision(
                        DecisionOutcome.COMMITTED,
                        state.document_id,
                        state.digest,
                        self._clock.now(),
                    ),
                )
                self._faults.hit(AFTER_COMMIT)
            if decision.outcome is not DecisionOutcome.COMMITTED or decision.digest != state.digest:
                raise AdmissionError(ABANDONED)
            try:
                activate_operation(self._store, state, request.reservation, self._clock.now())
            except (PreconditionFailed, WriteConflict):
                latest = self._store.get_strong(request.reservation)
                if latest is None or ActionState.read(latest).status is not ReservationState.ACTIVE:
                    raise
            self._journal.mark_confirmed(state.target, state.owner)
        deadline = date.fromisoformat(state.nominal_deadline) if state.nominal_deadline else None
        return ActionReceipt(
            state.reference,
            state.revision,
            replay,
            deadline,
            deadline is not None and self._clock.now().astimezone(ECUADOR).date() > deadline,
        )

    def reconcile(self, key: StateKey, environment: FiscalEnvironment) -> bool:
        pending = self._store.get_strong(key)
        if pending is None:
            return False
        fields = pending.attributes
        deadline = fields.get(DUE_TIME)
        if (
            fields.get("operation") not in tuple(ActionKind)
            or fields.get("state") != AdmissionRecordState.PENDING
            or fields.get("fiscalEnvironment") != environment
            or type(deadline) is not int
            or deadline > epoch_ms(self._clock.now())
        ):
            return False
        state = ActionState.read(
            StateItem(pending.key, {**fields, "state": ReservationState.RESERVED})
        )
        if key != admission_state_key(state.owner):
            return False
        reference = StateKey(
            f"DOC#{state.document_id}", f"{state.kind.key_prefix}#{state.reference}"
        )
        decision = self._journal.decision(state.target, state.owner)
        if decision is None:
            decision = self._journal.record(
                state.target, state.owner, AdmissionDecision(DecisionOutcome.ABANDONED)
            )
        try:
            if decision.outcome is DecisionOutcome.COMMITTED and decision.digest == state.digest:
                activate_operation(self._store, state, reference, self._clock.now())
                self._journal.mark_confirmed(state.target, state.owner)
                return True
            if decision.outcome is DecisionOutcome.ABANDONED:
                abandon_operation(self._store, state, reference)
                return True
        except (PreconditionFailed, WriteConflict):
            return False
        return False


def _anchor_payload(
    current_revision: object, request: ActionRequest, now: datetime
) -> dict[str, JsonValue]:
    if type(current_revision) is not int:
        raise AdmissionError(UNAVAILABLE)
    return {**request.payload, "revision": current_revision, "requestedAt": now.isoformat()}
