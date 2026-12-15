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
from invoicing.application.admission.batch_envelope import BatchEnvelope
from invoicing.application.admission.batch_request import BatchRequest
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.admission.credit_note_limit import NoteReservation
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.family_gate import (
    environment_allows_family,
    require_family_enabled,
)
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.admission.manifest_admission import ManifestAdmission
from invoicing.application.admission.modified_document_reference import (
    note_reservation,
    prepare_note,
)
from invoicing.application.admission.prepare_correction import prepare_correction
from invoicing.application.batches.import_row import ImportRow
from invoicing.application.due_index import epoch_ms
from invoicing.application.series.series_error_code import conflict_code
from invoicing.application.signing.issuer_profile import load_issuer_profile
from invoicing.domain.civil_date import EstablishmentZone, civil_date
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import PayloadValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.domain.ulid import ULID_ENTROPY_BITS, encode_ulid
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.objects.object_unavailable import ObjectUnavailable
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.write_conflict import WriteConflict

type AdmissionRequest = InvoiceRequest | BatchRequest
type ReservationResult = (
    tuple[AdmissionAnchor, BusinessReservation | AdmissionDecision] | AdmissionOutcome
)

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
        self._manifests = ManifestAdmission(objects, clock, faults)
        self._state = AdmissionState(state, observer)
        self._activator = AdmissionActivator(self._state, self._journal, faults)
        self._clock = clock
        self._faults = faults
        self._validate_size = validate_size

    def admit_batch(
        self, scope: AdmissionScope, idempotency_key: str, payload: dict[str, PayloadValue]
    ) -> AdmissionOutcome:
        profile = (
            None
            if payload.get("documentType") == DocumentFamily.INVOICE
            else load_issuer_profile(self._store, scope.target)
        )
        try:
            if "uploadId" in payload:
                envelope = BatchEnvelope.read(payload, scope, profile)
                manifest = self._manifests.upload(scope, envelope)
                return self.admit(
                    BatchRequest.from_manifest(scope, idempotency_key, envelope, manifest)
                )
            return self.admit(BatchRequest.from_payload(scope, idempotency_key, payload, profile))
        except ObjectUnavailable:
            raise AdmissionError(UNAVAILABLE) from None

    def admit(
        self,
        request: AdmissionRequest,
        *,
        before_anchor: Callable[[InvoiceRequest], None] | None = None,
    ) -> AdmissionOutcome:
        if not environment_allows_family(request.family, request.scope.environment):
            raise AdmissionError(PURCHASE_SETTLEMENT_PRODUCTION_BLOCKED)
        try:
            reserved = self.reserve(request, before_anchor)
            if isinstance(reserved, AdmissionOutcome):
                return reserved
            anchor, progress = reserved
            if isinstance(progress, AdmissionDecision):
                return self._resolve(request, anchor, progress, replay=True)
            return self._commit(request, anchor, progress)
        except WriteConflict:
            raise AdmissionError(IN_PROGRESS) from None

    def read(self, scope: AdmissionScope, document_id: str) -> AdmissionOutcome:
        header = self.confirmed_header(scope, document_id)
        status = header.attributes["fiscalStatus"]
        if status == FiscalStatus.ADMISSION_PENDING:
            return self._accepted(document_id)
        code = conflict_code(str(status), header.attributes.get("errorCode"))
        return AdmissionOutcome(document_id, FiscalStatus(str(status)), error_code=code)

    def confirmed_header(
        self, scope: AdmissionScope, identifier: str, *, batch: bool = False
    ) -> StateItem:
        header = self._state.header(identifier, batch=batch)
        if header is None or header.attributes.get("issuerId") != scope.issuer_id:
            raise AdmissionError(NOT_FOUND)
        fields = header.attributes
        if fields.get("fiscalEnvironment") != scope.environment:
            raise AdmissionError(NOT_FOUND)
        if (batch or "batchId" in fields) and fields.get("clientId") != scope.client_id:
            raise AdmissionError(NOT_FOUND)
        external = fields.get("batchExternalId" if batch else "externalId")
        owner = fields.get("admissionKey")
        status = fields.get("fiscalStatus")
        if (
            not isinstance(external, str)
            or not isinstance(owner, str)
            or not isinstance(status, str)
        ):
            raise AdmissionError(UNAVAILABLE)
        if status == FiscalStatus.ABANDONED:
            raise AdmissionError(NOT_CONFIRMED)
        if status != FiscalStatus.ADMISSION_PENDING:
            return header
        self._recover_activation(scope, identifier, owner, external)
        if not batch:
            return header
        recovered = self._state.header(identifier, batch=True)
        if recovered is None or recovered.attributes.get("fiscalStatus") != FiscalStatus.ACCEPTED:
            raise AdmissionError(UNAVAILABLE)
        return recovered

    def _recover_activation(
        self, scope: AdmissionScope, identifier: str, owner: str, external: str
    ) -> None:
        decision = self._journal.decision(scope.target, owner)
        if decision is None or decision.outcome != DecisionOutcome.COMMITTED:
            raise AdmissionError(NOT_CONFIRMED)
        if decision.document_id != identifier or decision.digest is None:
            raise AdmissionError(UNAVAILABLE)
        identity = BusinessReservation(
            owner, identifier, decision.digest, ReservationState.RESERVED
        )
        self._activator.apply(scope.target, external, identity, decision)

    def reserve(
        self,
        request: AdmissionRequest,
        before_anchor: Callable[[InvoiceRequest], None] | None = None,
    ) -> ReservationResult:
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
        if (
            isinstance(request, BatchRequest)
            and anchor.business_reference != request.business_reference
        ):
            raise AdmissionError(KEY_REUSED)
        if request.digest != anchor.digest:
            raise AdmissionError(KEY_REUSED)
        decision = self._journal.decision(request.scope.target, request.admission_key)
        if decision is not None:
            return anchor, decision
        return anchor, self._claim(request, anchor, limit)

    def prepare_row(
        self, request: InvoiceRequest, row: ImportRow
    ) -> tuple[str | None, tuple[StateOperation, ...]]:
        existing = self._state.reservation_for(request.reservation_key)
        if existing is not None:
            if existing.state != ReservationState.ACTIVE:
                raise AdmissionError(IN_PROGRESS)
            return self._business_replay(request, existing).document_id, ()
        prepared, limit = self._prepare_invoice(request, None)
        if limit is not None:
            limit.require_capacity()
        return None, self._state.batch_document(prepared, row, limit, self._clock.now())

    def _create_anchor(
        self, request: AdmissionRequest, before_anchor: Callable[[InvoiceRequest], None] | None
    ) -> tuple[AdmissionAnchor, NoteReservation | None]:
        limit = None
        if isinstance(request, InvoiceRequest):
            request, limit = self._prepare_invoice(request, before_anchor)
        identifier = (
            request.correction.document_id
            if isinstance(request, InvoiceRequest) and request.correction is not None
            else encode_ulid(self._clock.now(), randbits(ULID_ENTROPY_BITS))
        )
        if isinstance(request, BatchRequest):
            request = self._manifests.copy(request, identifier)
        anchor = self._journal.create_anchor(request, identifier)
        self._faults.hit(AFTER_ANCHOR)
        return anchor, limit

    def _prepare_invoice(
        self, request: InvoiceRequest, before_anchor: Callable[[InvoiceRequest], None] | None
    ) -> tuple[InvoiceRequest, NoteReservation | None]:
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
        return request, limit

    def _require_enabled_and_not_future(self, request: InvoiceRequest) -> None:
        profile = load_issuer_profile(self._store, request.scope.target)
        require_family_enabled(profile, request.family, request.scope.environment)
        if request.number.issue_date > civil_date(self._clock.now(), EstablishmentZone.GUAYAQUIL):
            raise AdmissionError(INVALID_REQUEST)

    def _claim(
        self, request: AdmissionRequest, anchor: AdmissionAnchor, limit: NoteReservation | None
    ) -> BusinessReservation | AdmissionDecision:
        reservation = self._state.reservation_for(request.reservation_key)
        if reservation is None:
            reservation = self._reserve(request, anchor, limit)
        if reservation is None:
            raise AdmissionError(IN_PROGRESS)
        if reservation.owner != request.admission_key:
            superseded = AdmissionDecision(DecisionOutcome.SUPERSEDED, reservation.document_id)
            return self._journal.record(request.scope.target, request.admission_key, superseded)
        if reservation.document_id != anchor.document_id or reservation.digest != anchor.digest:
            raise AdmissionError(UNAVAILABLE)
        self._faults.hit(AFTER_RESERVATION)
        return reservation

    def _prepare_batch_decision(
        self, request: AdmissionRequest, anchor: AdmissionAnchor
    ) -> int | None:
        if not isinstance(request, BatchRequest):
            return None
        pending = self._state.pending(request.admission_key, request.scope.environment)
        if pending is None or not pending.batch or pending.document_id != anchor.document_id:
            return None
        if pending.due_at is None or epoch_ms(self._clock.now()) > pending.due_at:
            return None
        self._manifests.protect(self._journal, pending)
        return pending.due_at

    def _commit(
        self, request: AdmissionRequest, anchor: AdmissionAnchor, reservation: BusinessReservation
    ) -> AdmissionOutcome:
        existing = self._journal.decision(request.scope.target, request.admission_key)
        if existing is not None:
            return self._resolve(request, anchor, existing, replay=True)
        deadline = self._prepare_batch_decision(request, anchor)
        latest = self._state.reservation_for(request.reservation_key)
        if latest is None or latest != reservation or latest.state != ReservationState.RESERVED:
            concurrent = self._journal.decision(request.scope.target, request.admission_key)
            if concurrent is None:
                raise AdmissionError(IN_PROGRESS)
            return self._resolve(request, anchor, concurrent, replay=True)
        now = self._clock.now()
        if isinstance(request, BatchRequest) and (deadline is None or epoch_ms(now) > deadline):
            raise AdmissionError(IN_PROGRESS)
        decision = AdmissionDecision(
            DecisionOutcome.COMMITTED, anchor.document_id, anchor.digest, now
        )
        stored = self._journal.record(request.scope.target, request.admission_key, decision)
        if stored is decision:
            self._faults.hit(AFTER_COMMIT)
        return self._resolve(request, anchor, stored, replay=stored is not decision)

    def _reserve(
        self, request: AdmissionRequest, anchor: AdmissionAnchor, limit: NoteReservation | None
    ) -> BusinessReservation | None:
        note = (
            request
            if (
                isinstance(request, InvoiceRequest)
                and request.family in (DocumentFamily.CREDIT_NOTE, DocumentFamily.DEBIT_NOTE)
                and request.correction is None
            )
            else None
        )
        if note is not None and limit is None:
            limit = note_reservation(self._store, note)
        with suppress(PreconditionFailed):
            self._state.reserve(request, anchor, self._clock.now(), credit_limit=limit)
        reservation = self._state.reservation_for(request.reservation_key)
        if reservation is None and note is not None:
            note_reservation(self._store, note).require_capacity()
        return reservation

    def _resolve(
        self,
        request: AdmissionRequest,
        anchor: AdmissionAnchor,
        decision: AdmissionDecision,
        *,
        replay: bool,
    ) -> AdmissionOutcome:
        correction = request.correction if isinstance(request, InvoiceRequest) else None
        if decision.outcome == DecisionOutcome.SUPERSEDED:
            if correction is not None:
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
            correction,
        )
        self._activator.apply(request.scope.target, request.business_reference, identity, decision)
        return self._accepted(
            anchor.document_id,
            replay=replay,
            batch=isinstance(request, BatchRequest),
            revision=identity.correction.revision if identity.correction else None,
        )

    def _resolve_superseded(
        self, request: AdmissionRequest, winner_id: str | None
    ) -> AdmissionOutcome:
        if (
            winner_id is None
            or (header := self._state.header(winner_id, batch=isinstance(request, BatchRequest)))
            is None
        ):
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
        self, request: AdmissionRequest, reservation: BusinessReservation
    ) -> AdmissionOutcome:
        if reservation.digest != request.digest:
            raise AdmissionError(BUSINESS_CONFLICT)
        if reservation.state == ReservationState.RESERVED:
            raise AdmissionError(IN_PROGRESS)
        return self._accepted(
            reservation.document_id,
            replay=True,
            batch=isinstance(request, BatchRequest),
            revision=reservation.correction.revision if reservation.correction else None,
        )

    def _accepted(
        self,
        document_id: str,
        *,
        replay: bool = False,
        revision: int | None = None,
        batch: bool = False,
    ) -> AdmissionOutcome:
        header = self._state.header(document_id, batch=batch)
        status = header.attributes.get("fiscalStatus") if header is not None else None
        if not isinstance(status, str) or status == FiscalStatus.ADMISSION_PENDING:
            return AdmissionOutcome(document_id, FiscalStatus.ACCEPTED, replay, revision)
        return AdmissionOutcome(document_id, FiscalStatus(status), replay, revision)
