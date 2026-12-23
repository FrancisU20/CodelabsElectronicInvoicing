from collections.abc import Callable
from contextlib import suppress
from datetime import date
from secrets import randbits

from invoicing.application.admission.admission_activator import AFTER_ACTIVATION as AFTER_ACTIVATION
from invoicing.application.admission.admission_activator import AdmissionActivator
from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_error import (
    BULK_CAPACITY_EXCEEDED,
    IN_PROGRESS,
    INVALID_REQUEST,
    KEY_REUSED,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_outcome import AdmissionOutcome
from invoicing.application.admission.admission_request import AdmissionRequest
from invoicing.application.admission.admission_resolution import AdmissionResolution
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.admission.batch_capacity import reservation as reserve_capacity
from invoicing.application.admission.batch_envelope import BATCH_MAX_ROWS, BatchEnvelope
from invoicing.application.admission.batch_request import BatchRequest
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.admission.credit_note_limit import NoteReservation
from invoicing.application.admission.custody_guard import custody_guard
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.family_gate import (
    require_family_enabled,
)
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.admission.manifest_admission import ManifestAdmission
from invoicing.application.admission.modified_document_reference import (
    note_reservation,
    prepare_note,
)
from invoicing.application.admission.prepare_correction import prepare_correction
from invoicing.application.admission.source_payload import SourcePayload
from invoicing.application.admission.vat_rate_policy import require_vat_rates
from invoicing.application.due_index import epoch_ms
from invoicing.application.import_row import ImportRow
from invoicing.application.series.numbering_mode import NumberingMode
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_identity import MAX_SEQUENTIAL
from invoicing.application.signing.issuer_profile import load_issuer_profile
from invoicing.domain.civil_date import EstablishmentZone, civil_date
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import PayloadValue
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
        self._journal = AdmissionJournal(objects, clock)
        self._source = SourcePayload(state, self._journal, observer)
        self._manifests = ManifestAdmission(objects, clock, faults)
        self._state = AdmissionState(state, observer)
        self._resolution = AdmissionResolution(
            self._state, self._journal, AdmissionActivator(self._state, self._journal, faults)
        )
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
        try:
            reserved = self.reserve(request, before_anchor)
            if isinstance(reserved, AdmissionOutcome):
                return reserved
            anchor, progress = reserved
            if isinstance(progress, AdmissionDecision):
                return self._resolution.resolve(request, anchor, progress, replay=True)
            return self._commit(request, anchor, progress)
        except WriteConflict:
            raise AdmissionError(IN_PROGRESS) from None

    def read(self, scope: AdmissionScope, document_id: str) -> AdmissionOutcome:
        return self._resolution.read(scope, document_id)

    def confirmed_header(
        self, scope: AdmissionScope, identifier: str, *, batch: bool = False
    ) -> StateItem:
        return self._resolution.confirmed_header(scope, identifier, batch=batch)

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
                    return self._resolution.business_replay(request, existing)
        resuming = anchor is not None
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
        if anchor.custody.archived or anchor.custody != request.scope.custody:
            raise AdmissionError(UNAVAILABLE)
        return anchor, self._claim(request, anchor, limit, resuming=resuming)

    def prepare_row(
        self, request: InvoiceRequest, row: ImportRow
    ) -> tuple[str | None, tuple[StateOperation, ...]]:
        if request.scope.custody.archived:
            raise AdmissionError(UNAVAILABLE)
        existing = self._state.reservation_for(request.reservation_key)
        if existing is not None:
            if existing.state != ReservationState.ACTIVE:
                raise AdmissionError(IN_PROGRESS)
            return self._resolution.business_replay(request, existing).document_id, ()
        prepared, limit = self._prepare_invoice(request, None)
        self._require_date_order(prepared)
        if limit is not None:
            limit.require_capacity()
        return None, self._state.batch_document(prepared, row, limit, self._clock.now())

    def _create_anchor(
        self, request: AdmissionRequest, before_anchor: Callable[[InvoiceRequest], None] | None
    ) -> tuple[AdmissionAnchor, NoteReservation | None]:
        if request.scope.enforce_profile:
            custody_guard(self._store, request.scope, int(self._clock.now().timestamp()))
        if request.scope.custody.archived:
            raise AdmissionError(UNAVAILABLE)
        limit = None
        if isinstance(request, InvoiceRequest):
            request, limit = self._prepare_invoice(request, before_anchor)
            self._require_date_order(request)
        identifier = (
            request.correction.document_id
            if isinstance(request, InvoiceRequest) and request.correction is not None
            else encode_ulid(self._clock.now(), randbits(ULID_ENTROPY_BITS))
        )
        if isinstance(request, BatchRequest):
            _require_batch_limit(request)
            if self._store.isolate_bulk:
                try:
                    reserve_capacity(self._store, request.scope.target, request.row_count)
                except AdmissionError as error:
                    if error.code != BULK_CAPACITY_EXCEEDED or not self._state.reservation_for(
                        request.reservation_key
                    ):
                        raise
            request = self._manifests.copy(request, identifier)
        anchor = self._journal.create_anchor(request, identifier)
        self._faults.hit(AFTER_ANCHOR)
        return anchor, limit

    def _prepare_invoice(
        self, request: InvoiceRequest, before_anchor: Callable[[InvoiceRequest], None] | None
    ) -> tuple[InvoiceRequest, NoteReservation | None]:
        limit = None
        self._require_numbering(request)
        if request.correction is not None:
            request = prepare_correction(self._source, request, self._clock.now())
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
        require_vat_rates(request.payload, request.family)
        if self._validate_size is not None:
            self._validate_size(request)
        if before_anchor is not None:
            before_anchor(request)
        return request, limit

    def _require_date_order(self, request: InvoiceRequest) -> None:
        number = request.number
        if request.correction is not None:
            return
        counter = self._store.get_strong(number.series.counter)
        latest = counter.attributes.get("lastDispatchedDate") if counter else None
        if isinstance(latest, str) and number.issue_date < date.fromisoformat(latest):
            raise AdmissionError(SeriesErrorCode.DATE_ORDER_VIOLATION)

    def _require_numbering(self, request: InvoiceRequest) -> None:
        number = request.number
        if request.correction:
            if number.sequential is None:
                raise AdmissionError(INVALID_REQUEST)
            return
        counter = self._store.get_strong(number.series.counter)
        automatic = NumberingMode.read(counter) is NumberingMode.AUTOMATIC
        if automatic != (number.sequential is None):
            raise AdmissionError(INVALID_REQUEST)
        if automatic and counter:
            following = counter.attributes.get("nextToDispatch")
            if type(following) is int and following == MAX_SEQUENTIAL + 1:
                raise AdmissionError(SeriesErrorCode.EXHAUSTED)
            if (
                type(following) is not int
                or not 1 <= following <= MAX_SEQUENTIAL
                or counter.attributes.get("frozen") is not False
            ):
                raise AdmissionError(UNAVAILABLE)
            if number.issue_date > civil_date(self._clock.now(), EstablishmentZone.GUAYAQUIL):
                raise AdmissionError(INVALID_REQUEST)

    def _require_enabled_and_not_future(self, request: InvoiceRequest) -> None:
        profile = load_issuer_profile(self._store, request.scope.target)
        require_family_enabled(profile, request.family)
        if request.number.issue_date > civil_date(self._clock.now(), EstablishmentZone.GUAYAQUIL):
            raise AdmissionError(INVALID_REQUEST)

    def _claim(
        self,
        request: AdmissionRequest,
        anchor: AdmissionAnchor,
        limit: NoteReservation | None,
        *,
        resuming: bool,
    ) -> BusinessReservation | AdmissionDecision:
        reservation = self._state.reservation_for(request.reservation_key)
        if resuming and (reservation is None or reservation.owner == request.admission_key):
            _require_batch_limit(request)
        if reservation is None:
            if resuming and isinstance(request, InvoiceRequest) and request.correction is not None:
                prepare_correction(self._source, request, self._clock.now())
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
            return self._resolution.resolve(request, anchor, existing, replay=True)
        deadline = self._prepare_batch_decision(request, anchor)
        latest = self._state.reservation_for(request.reservation_key)
        if latest is None or latest != reservation or latest.state != ReservationState.RESERVED:
            concurrent = self._journal.decision(request.scope.target, request.admission_key)
            if concurrent is None:
                raise AdmissionError(IN_PROGRESS)
            return self._resolution.resolve(request, anchor, concurrent, replay=True)
        now = self._clock.now()
        if isinstance(request, BatchRequest) and (deadline is None or epoch_ms(now) > deadline):
            raise AdmissionError(IN_PROGRESS)
        decision = AdmissionDecision(
            DecisionOutcome.COMMITTED, anchor.document_id, anchor.digest, now
        )
        stored = self._journal.record(request.scope.target, request.admission_key, decision)
        if stored is decision:
            self._faults.hit(AFTER_COMMIT)
        return self._resolution.resolve(request, anchor, stored, replay=stored is not decision)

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
        try:
            with suppress(PreconditionFailed):
                self._state.reserve(request, anchor, self._clock.now(), credit_limit=limit)
        except AdmissionError as error:
            if error.code != BULK_CAPACITY_EXCEEDED:
                raise
            winner = self._state.reservation_for(request.reservation_key)
            if winner is None:
                raise
            return winner
        reservation = self._state.reservation_for(request.reservation_key)
        if reservation is None and isinstance(request, BatchRequest) and self._store.isolate_bulk:
            reserve_capacity(self._store, request.scope.target, request.row_count)
        if reservation is None and note is not None:
            note_reservation(self._store, note).require_capacity()
        return reservation


def _require_batch_limit(request: AdmissionRequest) -> None:
    if isinstance(request, BatchRequest) and request.row_count > BATCH_MAX_ROWS:
        raise AdmissionError(INVALID_REQUEST)
