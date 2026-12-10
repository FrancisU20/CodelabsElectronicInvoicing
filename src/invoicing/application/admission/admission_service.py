from contextlib import suppress
from secrets import randbits

from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_decision import (
    ABANDONED_OUTCOME,
    COMMITTED,
    SUPERSEDED,
    AdmissionDecision,
)
from invoicing.application.admission.admission_error import (
    ABANDONED,
    BUSINESS_CONFLICT,
    IN_PROGRESS,
    KEY_REUSED,
    NOT_CONFIRMED,
    NOT_FOUND,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_outcome import AdmissionOutcome
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.admission.business_reservation import RESERVED, BusinessReservation
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.ulid import ULID_ENTROPY_BITS, encode_ulid
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

AFTER_ANCHOR = FaultPoint("admission.after_anchor")
AFTER_RESERVATION = FaultPoint("admission.after_reservation")
AFTER_COMMIT = FaultPoint("admission.after_commit")
AFTER_ACTIVATION = FaultPoint("admission.after_activation")


class AdmissionService:
    def __init__(
        self, objects: ObjectStore, state: StateStore, clock: Clock, faults: FaultInjector
    ) -> None:
        self._journal = AdmissionJournal(objects)
        self._state = AdmissionState(state)
        self._clock = clock
        self._faults = faults

    def admit(self, request: InvoiceRequest) -> AdmissionOutcome:
        try:
            return self._admit(request)
        except WriteConflict:
            raise AdmissionError(IN_PROGRESS) from None

    def read(self, scope: AdmissionScope, document_id: str) -> AdmissionOutcome:
        header = self._state.header(document_id)
        if header is None or header.attributes.get("issuerId") != scope.issuer_id:
            raise AdmissionError(NOT_FOUND)
        if header.attributes.get("fiscalEnvironment") != scope.environment:
            raise AdmissionError(NOT_FOUND)
        match header.attributes:
            case {
                "admissionKey": str(owner),
                "externalId": str(external),
                "fiscalStatus": str(status),
            }:
                if status == FiscalStatus.ABANDONED:
                    raise AdmissionError(NOT_CONFIRMED)
                if status != FiscalStatus.ADMISSION_PENDING:
                    return AdmissionOutcome(document_id, FiscalStatus(status))
                decision = self._journal.decision(scope, owner)
                if decision is None or decision.outcome != COMMITTED:
                    raise AdmissionError(NOT_CONFIRMED)
                if decision.document_id != document_id or decision.digest is None:
                    raise AdmissionError(UNAVAILABLE)
                identity = BusinessReservation(owner, document_id, decision.digest, RESERVED)
                self._activate(scope, external, identity, decision)
                return self._accepted(document_id)
            case _:
                raise AdmissionError(UNAVAILABLE)

    def _admit(self, request: InvoiceRequest) -> AdmissionOutcome:
        anchor = self._journal.anchor(request.scope, request.admission_key)
        if anchor is None:
            existing = self._state.reservation(request.scope, request.external_id)
            if existing is not None:
                anchor = self._journal.anchor(request.scope, request.admission_key)
                if anchor is None:
                    return self._business_replay(request, existing)
        if anchor is None:
            identifier = encode_ulid(self._clock.now(), randbits(ULID_ENTROPY_BITS))
            anchor = self._journal.create_anchor(request, identifier)
            self._faults.hit(AFTER_ANCHOR)
        if request.digest != anchor.digest:
            raise AdmissionError(KEY_REUSED)
        decision = self._journal.decision(request.scope, request.admission_key)
        if decision is not None:
            return self._resolve(request, anchor, decision, replay=True)
        return self._reserve_and_commit(request, anchor)

    def _reserve_and_commit(
        self, request: InvoiceRequest, anchor: AdmissionAnchor
    ) -> AdmissionOutcome:
        reservation = self._state.reservation(request.scope, request.external_id)
        if reservation is None:
            with suppress(PreconditionFailed):
                self._state.reserve(request, anchor)
            reservation = self._state.reservation(request.scope, request.external_id)
        if reservation is None:
            raise AdmissionError(IN_PROGRESS)
        if reservation.owner != request.admission_key:
            return self._supersede(request, anchor, reservation)
        if reservation.document_id != anchor.document_id or reservation.digest != anchor.digest:
            raise AdmissionError(UNAVAILABLE)
        self._faults.hit(AFTER_RESERVATION)
        existing = self._journal.decision(request.scope, request.admission_key)
        if existing is not None:
            return self._resolve(request, anchor, existing, replay=True)
        latest = self._state.reservation(request.scope, request.external_id)
        if latest is None or latest != reservation or latest.state != RESERVED:
            concurrent = self._journal.decision(request.scope, request.admission_key)
            if concurrent is None:
                raise AdmissionError(IN_PROGRESS)
            return self._resolve(request, anchor, concurrent, replay=True)
        decision = AdmissionDecision(
            COMMITTED, anchor.document_id, anchor.digest, self._clock.now()
        )
        stored = self._journal.record(request.scope, request.admission_key, decision)
        if stored is decision:
            self._faults.hit(AFTER_COMMIT)
        return self._resolve(request, anchor, stored, replay=stored is not decision)

    def _supersede(
        self, request: InvoiceRequest, anchor: AdmissionAnchor, winner: BusinessReservation
    ) -> AdmissionOutcome:
        decision = AdmissionDecision(SUPERSEDED, winner.document_id)
        stored = self._journal.record(request.scope, request.admission_key, decision)
        return self._resolve(request, anchor, stored, replay=True)

    def _resolve(
        self,
        request: InvoiceRequest,
        anchor: AdmissionAnchor,
        decision: AdmissionDecision,
        *,
        replay: bool,
    ) -> AdmissionOutcome:
        if decision.outcome == SUPERSEDED:
            winner = self._state.reservation(request.scope, request.external_id)
            if winner is None or winner.document_id != decision.document_id:
                raise AdmissionError(IN_PROGRESS)
            return self._business_replay(request, winner)
        if decision.outcome == ABANDONED_OUTCOME:
            raise AdmissionError(ABANDONED)
        if decision.document_id != anchor.document_id or decision.digest != anchor.digest:
            raise AdmissionError(UNAVAILABLE)
        identity = BusinessReservation(
            request.admission_key, anchor.document_id, anchor.digest, RESERVED
        )
        self._activate(request.scope, request.external_id, identity, decision)
        return self._accepted(anchor.document_id, replay=replay)

    def _business_replay(
        self, request: InvoiceRequest, reservation: BusinessReservation
    ) -> AdmissionOutcome:
        if reservation.digest != request.digest:
            raise AdmissionError(BUSINESS_CONFLICT)
        if reservation.state == RESERVED:
            raise AdmissionError(IN_PROGRESS)
        decision = self._journal.decision(request.scope, reservation.owner)
        if (
            decision is None
            or decision.outcome != COMMITTED
            or decision.document_id != reservation.document_id
            or decision.digest != reservation.digest
        ):
            raise AdmissionError(UNAVAILABLE)
        return self._accepted(reservation.document_id, replay=True)

    def _activate(
        self,
        scope: AdmissionScope,
        external_id: str,
        identity: BusinessReservation,
        decision: AdmissionDecision,
    ) -> None:
        if decision.decided_at is None or decision.outcome != COMMITTED:
            raise AdmissionError(UNAVAILABLE)
        try:
            self._journal.mark_confirmed(scope, identity.owner)
            self._state.activate(scope, external_id, identity, decision.decided_at)
        except (PreconditionFailed, WriteConflict):
            return
        self._faults.hit(AFTER_ACTIVATION)

    def _accepted(self, document_id: str, *, replay: bool = False) -> AdmissionOutcome:
        header = self._state.header(document_id)
        status = header.attributes.get("fiscalStatus") if header is not None else None
        if not isinstance(status, str) or status == FiscalStatus.ADMISSION_PENDING:
            return AdmissionOutcome(document_id, FiscalStatus.ACCEPTED, replay)
        return AdmissionOutcome(document_id, FiscalStatus(status), replay)
