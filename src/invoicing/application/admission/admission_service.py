from collections.abc import Callable
from contextlib import suppress
from secrets import randbits

from invoicing.application.admission.admission_activator import AFTER_ACTIVATION as AFTER_ACTIVATION
from invoicing.application.admission.admission_activator import AdmissionActivator
from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_error import (
    ABANDONED,
    BUSINESS_CONFLICT,
    IN_PROGRESS,
    INVALID_REQUEST,
    KEY_REUSED,
    NOT_CONFIRMED,
    NOT_FOUND,
    PURCHASE_SETTLEMENT_PRODUCTION_BLOCKED,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_outcome import AdmissionOutcome
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.admission.credit_note_limit import NoteReservation
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.family_gate import (
    environment_allows_family,
    require_family_enabled,
)
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.admission.modified_document_reference import (
    note_reservation,
    prepare_note,
)
from invoicing.application.admission.prepare_correction import prepare_correction
from invoicing.application.signing.issuer_profile import load_issuer_profile
from invoicing.domain.civil_date import EstablishmentZone, civil_date
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.domain.states.transition_observer import TransitionObserver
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


class AdmissionService:
    def __init__(
        self,
        objects: ObjectStore,
        state: StateStore,
        clock: Clock,
        faults: FaultInjector,
        *,
        observer: TransitionObserver,
        validate_size: Callable[[InvoiceRequest], None] | None = None,
    ) -> None:
        self._store = state
        self._journal = AdmissionJournal(objects)
        self._state = AdmissionState(state, observer)
        self._activator = AdmissionActivator(self._state, self._journal, faults)
        self._clock = clock
        self._faults = faults
        self._validate_size = validate_size

    def admit(
        self,
        request: InvoiceRequest,
        *,
        before_anchor: Callable[[InvoiceRequest], None] | None = None,
    ) -> AdmissionOutcome:
        if not environment_allows_family(request.family, request.scope.environment):
            raise AdmissionError(PURCHASE_SETTLEMENT_PRODUCTION_BLOCKED)
        try:
            return self._admit(request, before_anchor)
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
                decision = self._journal.decision(scope.target, owner)
                if decision is None or decision.outcome != DecisionOutcome.COMMITTED:
                    raise AdmissionError(NOT_CONFIRMED)
                if decision.document_id != document_id or decision.digest is None:
                    raise AdmissionError(UNAVAILABLE)
                identity = BusinessReservation(
                    owner, document_id, decision.digest, ReservationState.RESERVED
                )
                self._activator.apply(scope.target, external, identity, decision)
                return self._accepted(document_id)
            case _:
                raise AdmissionError(UNAVAILABLE)

    def _admit(
        self, request: InvoiceRequest, before_anchor: Callable[[InvoiceRequest], None] | None
    ) -> AdmissionOutcome:
        limit = None
        anchor = self._journal.anchor(request.scope.target, request.admission_key)
        if anchor is None:
            existing = self._state.reservation_for(request.reservation_key)
            if existing is not None:
                anchor = self._journal.anchor(request.scope.target, request.admission_key)
                if anchor is None:
                    return self._business_replay(request, existing)
        if anchor is None:
            anchor, limit = self._create_anchor(request, before_anchor)
        if request.digest != anchor.digest:
            raise AdmissionError(KEY_REUSED)
        decision = self._journal.decision(request.scope.target, request.admission_key)
        if decision is not None:
            return self._resolve(request, anchor, decision, replay=True)
        return self._reserve_and_commit(request, anchor, limit)

    def _create_anchor(
        self, request: InvoiceRequest, before_anchor: Callable[[InvoiceRequest], None] | None
    ) -> tuple[AdmissionAnchor, NoteReservation | None]:
        limit = None
        if request.correction is not None:
            request = prepare_correction(self._store, self._journal, request)
        if request.family is DocumentFamily.DEBIT_NOTE:
            self._require_enabled_and_not_future(request)
            request, reservation = prepare_note(self._store, request)
            if request.correction is None:
                limit = reservation
        elif request.family is DocumentFamily.CREDIT_NOTE and request.correction is None:
            request, limit = prepare_note(self._store, request)
        if request.family in (
            DocumentFamily.PURCHASE_SETTLEMENT,
            DocumentFamily.WITHHOLDING,
            DocumentFamily.REMISSION_GUIDE,
        ):
            self._require_enabled_and_not_future(request)
        if self._validate_size is not None:
            self._validate_size(request)
        if before_anchor is not None:
            before_anchor(request)
        identifier = (
            request.correction.document_id
            if request.correction is not None
            else encode_ulid(self._clock.now(), randbits(ULID_ENTROPY_BITS))
        )
        anchor = self._journal.create_anchor(request, identifier)
        self._faults.hit(AFTER_ANCHOR)
        return anchor, limit

    def _require_enabled_and_not_future(self, request: InvoiceRequest) -> None:
        profile = load_issuer_profile(self._store, request.scope.target)
        require_family_enabled(profile, request.family, request.scope.environment)
        if request.number.issue_date > civil_date(self._clock.now(), EstablishmentZone.GUAYAQUIL):
            raise AdmissionError(INVALID_REQUEST)

    def _reserve_and_commit(
        self, request: InvoiceRequest, anchor: AdmissionAnchor, limit: NoteReservation | None
    ) -> AdmissionOutcome:
        reservation = self._state.reservation_for(request.reservation_key)
        if reservation is None:
            reservation = self._reserve(request, anchor, limit)
        if reservation is None:
            raise AdmissionError(IN_PROGRESS)
        if reservation.owner != request.admission_key:
            return self._supersede(request, anchor, reservation)
        if reservation.document_id != anchor.document_id or reservation.digest != anchor.digest:
            raise AdmissionError(UNAVAILABLE)
        self._faults.hit(AFTER_RESERVATION)
        existing = self._journal.decision(request.scope.target, request.admission_key)
        if existing is not None:
            return self._resolve(request, anchor, existing, replay=True)
        latest = self._state.reservation_for(request.reservation_key)
        if latest is None or latest != reservation or latest.state != ReservationState.RESERVED:
            concurrent = self._journal.decision(request.scope.target, request.admission_key)
            if concurrent is None:
                raise AdmissionError(IN_PROGRESS)
            return self._resolve(request, anchor, concurrent, replay=True)
        decision = AdmissionDecision(
            DecisionOutcome.COMMITTED, anchor.document_id, anchor.digest, self._clock.now()
        )
        stored = self._journal.record(request.scope.target, request.admission_key, decision)
        if stored is decision:
            self._faults.hit(AFTER_COMMIT)
        return self._resolve(request, anchor, stored, replay=stored is not decision)

    def _reserve(
        self, request: InvoiceRequest, anchor: AdmissionAnchor, limit: NoteReservation | None
    ) -> BusinessReservation | None:
        new_note = (
            request.family in (DocumentFamily.CREDIT_NOTE, DocumentFamily.DEBIT_NOTE)
            and request.correction is None
        )
        if new_note and limit is None:
            limit = note_reservation(self._store, request)
        with suppress(PreconditionFailed):
            self._state.reserve(request, anchor, self._clock.now(), credit_limit=limit)
        reservation = self._state.reservation_for(request.reservation_key)
        if reservation is None and new_note:
            note_reservation(self._store, request).require_capacity()
        return reservation

    def _supersede(
        self, request: InvoiceRequest, anchor: AdmissionAnchor, winner: BusinessReservation
    ) -> AdmissionOutcome:
        decision = AdmissionDecision(DecisionOutcome.SUPERSEDED, winner.document_id)
        stored = self._journal.record(request.scope.target, request.admission_key, decision)
        return self._resolve(request, anchor, stored, replay=True)

    def _resolve(
        self,
        request: InvoiceRequest,
        anchor: AdmissionAnchor,
        decision: AdmissionDecision,
        *,
        replay: bool,
    ) -> AdmissionOutcome:
        if decision.outcome == DecisionOutcome.SUPERSEDED:
            if request.correction is not None:
                winner = self._state.reservation_for(request.reservation_key)
                if winner is None or winner.document_id != decision.document_id:
                    raise AdmissionError(IN_PROGRESS)
                return self._business_replay(request, winner)
            return self._resolve_superseded(request, decision.document_id)
        if decision.outcome == DecisionOutcome.ABANDONED:
            raise AdmissionError(ABANDONED)
        if decision.document_id != anchor.document_id or decision.digest != anchor.digest:
            raise AdmissionError(UNAVAILABLE)
        identity = BusinessReservation(
            request.admission_key,
            anchor.document_id,
            anchor.digest,
            ReservationState.RESERVED,
            request.correction,
        )
        self._activator.apply(request.scope.target, request.business_reference, identity, decision)
        return self._accepted(
            anchor.document_id,
            replay=replay,
            revision=identity.correction.revision if identity.correction else None,
        )

    def _resolve_superseded(
        self, request: InvoiceRequest, winner_id: str | None
    ) -> AdmissionOutcome:
        if winner_id is None or (header := self._state.header(winner_id)) is None:
            raise AdmissionError(IN_PROGRESS)
        if (
            header.attributes.get("issuerId") != request.scope.issuer_id
            or header.attributes.get("fiscalEnvironment") != request.scope.environment
        ):
            raise AdmissionError(IN_PROGRESS)
        status = header.attributes.get("fiscalStatus")
        if status == FiscalStatus.ABANDONED:
            raise AdmissionError(ABANDONED)
        owner = header.attributes.get("admissionKey")
        if not isinstance(owner, str):
            raise AdmissionError(IN_PROGRESS)
        if status == FiscalStatus.ADMISSION_PENDING:
            decision = self._journal.decision(request.scope.target, owner)
            if decision is not None and decision.outcome == DecisionOutcome.ABANDONED:
                raise AdmissionError(ABANDONED)
        current = self._state.reservation_for(request.reservation_key)
        if current is None:
            raise AdmissionError(IN_PROGRESS)
        same_owner = current.owner == owner
        same_document = current.document_id == winner_id
        if same_owner != same_document:
            raise AdmissionError(IN_PROGRESS)
        return self._business_replay(request, current)

    def _business_replay(
        self, request: InvoiceRequest, reservation: BusinessReservation
    ) -> AdmissionOutcome:
        if reservation.digest != request.digest:
            raise AdmissionError(BUSINESS_CONFLICT)
        if reservation.state == ReservationState.RESERVED:
            raise AdmissionError(IN_PROGRESS)
        return self._accepted(
            reservation.document_id,
            replay=True,
            revision=reservation.correction.revision if reservation.correction else None,
        )

    def _accepted(
        self, document_id: str, *, replay: bool = False, revision: int | None = None
    ) -> AdmissionOutcome:
        header = self._state.header(document_id)
        status = header.attributes.get("fiscalStatus") if header is not None else None
        if not isinstance(status, str) or status == FiscalStatus.ADMISSION_PENDING:
            return AdmissionOutcome(document_id, FiscalStatus.ACCEPTED, replay, revision)
        return AdmissionOutcome(document_id, FiscalStatus(status), replay, revision)
