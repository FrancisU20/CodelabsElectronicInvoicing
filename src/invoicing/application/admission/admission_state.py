from datetime import datetime, timedelta

from invoicing.application.admission.abandonment_writes import abandonment_writes
from invoicing.application.admission.activation_writes import ActivationWrites
from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_error import (
    INVALID_REQUEST,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_records import (
    INITIAL_REVISION,
    admission_state_key,
    batch_header_key,
    batch_reference_key,
    business_key,
    document_header_key,
)
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.admission_writes import (
    batch_fields,
    create,
    header_fields,
    pending_admission,
    pending_header,
)
from invoicing.application.admission.batch_capacity import adjust, reservation
from invoicing.application.admission.batch_request import BATCH_OPERATION, BatchRequest
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.admission.correction_identity import (
    CORRECTION_OPERATION,
    CORRECTION_OWNER,
)
from invoicing.application.admission.correction_reservation import (
    correction_fields,
    grant_correction,
    hold_correction,
    read_correction,
)
from invoicing.application.admission.credit_invoice_snapshot import credit_invoice_snapshot
from invoicing.application.admission.credit_note_limit import (
    NoteReservation,
)
from invoicing.application.admission.custody_guard import custody_guard
from invoicing.application.admission.invoice_request import (
    InvoiceRequest,
)
from invoicing.application.admission.pending_admission import PendingAdmission
from invoicing.application.document_actions.cancellation_state import guard_credit_reservation
from invoicing.application.document_effects import (
    append_feed,
    enqueue_turn,
)
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import (
    DUE_TIME,
)
from invoicing.application.import_row import ImportRow
from invoicing.application.series.numbering_mode import MODE, NumberingMode
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore

ADMISSION_TIMEOUT = timedelta(minutes=15)


class AdmissionState:
    def __init__(self, store: StateStore, observer: TransitionObserver) -> None:
        self._store = store
        self._observer = observer

    def header(self, identifier: str, *, batch: bool = False) -> StateItem | None:
        return self._store.get_strong(
            batch_header_key(identifier) if batch else document_header_key(identifier)
        )

    def reservation_for(self, reservation_key: StateKey) -> BusinessReservation | None:
        stored = self._store.get_strong(reservation_key)
        if stored is None:
            return None
        match stored.attributes:
            case {
                "ownerAdmissionKey": str(owner),
                "resourceId": str(identifier),
                "payloadHash": str(digest),
                "state": str(state),
            } if state in {ReservationState.RESERVED, ReservationState.ACTIVE}:
                return BusinessReservation(
                    owner,
                    identifier,
                    digest,
                    ReservationState(state),
                    read_correction(stored.attributes, identifier),
                )
            case _:
                raise AdmissionError(UNAVAILABLE)

    def reserve(
        self,
        request: InvoiceRequest | BatchRequest,
        anchor: AdmissionAnchor,
        at: datetime,
        *,
        credit_limit: NoteReservation | None = None,
        restoring: bool = False,
    ) -> None:
        if anchor.custody.archived:
            raise AdmissionError(UNAVAILABLE)
        key, identifier = request.admission_key, anchor.document_id
        correction = request.correction if isinstance(request, InvoiceRequest) else None
        admission = pending_admission(request, anchor, at + ADMISSION_TIMEOUT)
        reference = create(
            request.reservation_key,
            {
                "state": ReservationState.RESERVED,
                "resourceId": identifier,
                "ownerAdmissionKey": key,
                "payloadHash": anchor.digest,
                **correction_fields(correction),
            },
        )
        operations: tuple[StateOperation, ...] = (
            admission,
            reference,
            self._reserve_header(request, anchor, credit_limit),
        )
        if isinstance(request, InvoiceRequest) and not restoring:
            operations += self._external_marker(request)
        if isinstance(request, BatchRequest) and self._store.isolate_bulk:
            target = request.scope.target
            capacity = (
                adjust(target, rows=request.row_count, batches=1)
                if restoring
                else reservation(self._store, target, request.row_count)
            )
            operations += (capacity,)
        if request.scope.enforce_profile:
            operations += (custody_guard(self._store, request.scope, int(at.timestamp())),)
        if credit_limit is not None:
            operations += (guard_credit_reservation(credit_limit.reserve(request.scope.target)),)
        self._store.transact(operations)

    def batch_document(
        self, request: InvoiceRequest, row: ImportRow, limit: NoteReservation | None, at: datetime
    ) -> tuple[StateOperation, ...]:
        scope = request.scope
        fields = batch_fields(request, row, limit)
        progress = DocumentProgress(scope.target, row.document_id, INITIAL_REVISION)
        intent = enqueue_turn(progress, at)
        intent.state_item.attributes["batchId"] = row.checkpoint.batch_id
        reference = create(
            request.reservation_key,
            {
                "state": ReservationState.ACTIVE,
                "resourceId": row.document_id,
                "ownerAdmissionKey": request.admission_key,
                "payloadHash": request.digest,
            },
        )
        index: tuple[StateOperation, ...] = ()
        if request.number.sequential is not None:
            number = request.number.series.number(request.number.sequential)
            if self._store.get_strong(number) is None:
                index = (create(number, {"documentId": row.document_id}),)
        guards = (guard_credit_reservation(limit.reserve(scope.target)),) if limit else ()
        return (
            create(document_header_key(row.document_id), fields),
            reference,
            *index,
            *self._external_marker(request),
            *guards,
            intent,
            *append_feed(self._store, progress, FiscalStatus.ACCEPTED, at),
        )

    def _external_marker(self, request: InvoiceRequest) -> tuple[StatePut, ...]:
        if (
            request.family is not DocumentFamily.INVOICE
            or request.correction
            or request.number.sequential is None
        ):
            return ()
        series = request.number.series
        counter = self._store.get_strong(series.counter)
        if NumberingMode.read(counter) is NumberingMode.AUTOMATIC:
            raise AdmissionError(INVALID_REQUEST)
        if counter:
            return ()
        marker = self._store.get_strong(series.numbering)
        if marker:
            if NumberingMode.read(marker) is not NumberingMode.EXTERNAL:
                raise AdmissionError(INVALID_REQUEST)
            return ()
        return (create(series.numbering, {MODE: NumberingMode.EXTERNAL}),)

    def _reserve_header(
        self,
        request: InvoiceRequest | BatchRequest,
        anchor: AdmissionAnchor,
        limit: NoteReservation | None,
    ) -> StatePut | StatePatch:
        if isinstance(request, BatchRequest):
            return create(
                batch_header_key(anchor.document_id),
                {
                    "batchExternalId": request.business_reference,
                    "documentType": request.family,
                    "rowCount": request.row_count,
                    "importedThrough": 0,
                    **header_fields(request, anchor),
                },
            )
        if request.correction is not None:
            return hold_correction(self._store, request, request.correction)
        return pending_header(request, anchor, limit)

    def activate(
        self,
        target: AdmissionTarget,
        external_id: str,
        reservation: BusinessReservation,
        at: datetime,
        *,
        corrected_payload: dict[str, JsonValue] | None = None,
    ) -> bool:
        identifier, key = reservation.document_id, reservation.owner
        admission = self._store.get_strong(admission_state_key(key))
        if (
            admission is not None
            and admission.attributes.get("state") == AdmissionRecordState.ACTIVE
        ):
            if admission.attributes.get("resourceId") != identifier:
                raise AdmissionError(UNAVAILABLE)
            return False
        batch = admission is not None and admission.attributes.get("operation") == BATCH_OPERATION
        correction = reservation.correction
        revision = correction.revision if correction is not None else INITIAL_REVISION
        document = DocumentProgress(target, identifier, revision)
        reference_key = batch_reference_key if batch else business_key
        reference = correction.reservation_key if correction else reference_key(target, external_id)
        writes = ActivationWrites(self._store, self._observer)
        controls = writes.controls(reference, reservation, at)
        stored = self._active_header(identifier, batch)
        effects = (
            writes.resource(document, key, at, stored)
            if correction is None
            else grant_correction(
                self._store,
                document,
                key,
                at,
                updates=credit_invoice_snapshot(corrected_payload or {}),
            )
        )
        self._store.transact((*controls, *effects))
        return True

    def _active_header(self, identifier: str, batch: bool) -> StateItem:
        header = self.header(identifier, batch=batch)
        if header is None:
            raise AdmissionError(UNAVAILABLE)
        try:
            CustodyPolicy.read(header.attributes)
            return header
        except ValueError:
            raise AdmissionError(UNAVAILABLE) from None

    def pending(
        self, admission_key: str, environment: FiscalEnvironment
    ) -> PendingAdmission | None:
        item = self._store.get_strong(admission_state_key(admission_key))
        if item is None or item.attributes.get("state") != AdmissionRecordState.PENDING:
            return None
        identifier = item.attributes.get("resourceId")
        if not isinstance(identifier, str):
            return None
        batch = item.attributes.get("operation") == BATCH_OPERATION
        header = self.header(identifier, batch=batch)
        if item.attributes.get("operation") == CORRECTION_OPERATION:
            return _pending_correction(item, header, identifier, admission_key, environment)
        if header is None or header.attributes.get("admissionKey") != admission_key:
            return None
        issuer = header.attributes.get("issuerId")
        external = header.attributes.get("batchExternalId" if batch else "externalId")
        if (
            not isinstance(issuer, str)
            or not isinstance(external, str)
            or header.attributes.get("fiscalEnvironment") != environment
            or header.attributes.get("fiscalStatus") != FiscalStatus.ADMISSION_PENDING
        ):
            return None
        deadline = item.attributes.get(DUE_TIME)
        return PendingAdmission(
            AdmissionTarget(issuer, environment),
            admission_key,
            identifier,
            external,
            deadline if type(deadline) is int else None,
            batch=batch,
        )

    def abandon(self, pending: PendingAdmission, *, superseded: bool = False) -> None:
        self._store.transact(abandonment_writes(pending, self._store, self._observer, superseded))


def _pending_correction(
    item: StateItem,
    header: StateItem | None,
    identifier: str,
    owner: str,
    environment: FiscalEnvironment,
) -> PendingAdmission | None:
    if header is None or header.attributes.get(CORRECTION_OWNER) != owner:
        return None
    correction = read_correction(item.attributes, identifier)
    issuer = item.attributes.get("issuerId")
    due = item.attributes.get(DUE_TIME)
    if (
        correction is None
        or not isinstance(issuer, str)
        or item.attributes.get("fiscalEnvironment") != environment
    ):
        return None
    return PendingAdmission(
        AdmissionTarget(issuer, environment),
        owner,
        identifier,
        correction.reference,
        due if type(due) is int else None,
        correction,
    )
