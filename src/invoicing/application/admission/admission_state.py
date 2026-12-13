from datetime import datetime, timedelta

from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_records import (
    INITIAL_REVISION,
    admission_state_key,
    business_key,
    document_header_key,
)
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.admission.correction_identity import (
    CORRECTION_OPERATION,
    CORRECTION_OWNER,
)
from invoicing.application.admission.correction_reservation import (
    abandon_correction,
    correction_fields,
    grant_correction,
    hold_correction,
    read_correction,
)
from invoicing.application.admission.credit_invoice_snapshot import credit_invoice_snapshot
from invoicing.application.admission.credit_note_limit import (
    CREDIT_NOTE_CENTS,
    RESERVED_CREDIT_CENTS,
    CreditNoteLimit,
)
from invoicing.application.admission.credit_release import release_credit
from invoicing.application.admission.credit_tax_bases import (
    NOTE_VAT_BASE,
    RESERVED_VAT_BASE,
)
from invoicing.application.admission.invoice_request import MODIFIED_DOCUMENT_ID, InvoiceRequest
from invoicing.application.admission.pending_admission import PendingAdmission
from invoicing.application.document_actions.cancellation_state import guard_credit_reservation
from invoicing.application.document_effects import (
    ABSENT,
    append_feed,
    enqueue_turn,
)
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import (
    DUE_ATTRIBUTES,
    DUE_PARTITION,
    DUE_TIME,
    due_shard,
    epoch_ms,
)
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.state.state_value import StateScalar, StateValue

TRANSPORT_TTL = timedelta(days=30)
TRANSPORT_EXPIRY_ATTRIBUTE = "expiresAt"
ADMISSION_TIMEOUT = timedelta(minutes=15)


class AdmissionState:
    def __init__(self, store: StateStore, observer: TransitionObserver) -> None:
        self._store = store
        self._observer = observer

    def header(self, identifier: str) -> StateItem | None:
        return self._store.get_strong(document_header_key(identifier))

    def reservation(self, target: AdmissionTarget, external_id: str) -> BusinessReservation | None:
        return self.reservation_for(business_key(target, external_id))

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
        request: InvoiceRequest,
        anchor: AdmissionAnchor,
        at: datetime,
        *,
        credit_limit: CreditNoteLimit | None = None,
    ) -> None:
        key, identifier = request.admission_key, anchor.document_id
        correction = request.correction
        header_reservation = (
            _pending_header(request, anchor, credit_limit)
            if correction is None
            else hold_correction(self._store, request, correction)
        )
        self._store.transact(
            (
                _create(
                    admission_state_key(key),
                    {
                        "state": AdmissionRecordState.PENDING,
                        "resourceId": identifier,
                        "operation": request.operation,
                        **correction_fields(correction),
                        "issuerId": request.scope.issuer_id,
                        "fiscalEnvironment": request.scope.environment,
                        DUE_PARTITION: due_shard(request.scope.environment, key),
                        DUE_TIME: epoch_ms(at + ADMISSION_TIMEOUT),
                    },
                ),
                _create(
                    request.reservation_key,
                    {
                        "state": ReservationState.RESERVED,
                        "resourceId": identifier,
                        "ownerAdmissionKey": key,
                        "payloadHash": anchor.digest,
                        **correction_fields(correction),
                    },
                ),
                header_reservation,
                *(
                    (guard_credit_reservation(credit_limit.reserve(request.scope.target)),)
                    if credit_limit is not None
                    else ()
                ),
            )
        )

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
        activated = AdmissionRecordState.apply(
            Transition(AdmissionRecordState.PENDING, AdmissionRecordState.ACTIVE), self._observer
        )
        reserved = ReservationState.apply(
            Transition(reservation.state, ReservationState.ACTIVE), self._observer
        )
        correction = reservation.correction
        revision = correction.revision if correction is not None else INITIAL_REVISION
        document = DocumentProgress(target, identifier, revision)
        effects = (
            self._activate_invoice(document, key, at)
            if correction is None
            else grant_correction(
                self._store,
                document,
                key,
                at,
                updates=credit_invoice_snapshot(corrected_payload or {}),
            )
        )
        reference = correction.reservation_key if correction else business_key(target, external_id)
        self._store.transact(
            (
                _change(
                    admission_state_key(key),
                    {"state": activated},
                    {"state": AdmissionRecordState.PENDING, "resourceId": identifier},
                    remove=DUE_ATTRIBUTES,
                ),
                _change(
                    reference,
                    {"state": reserved},
                    {
                        "state": ReservationState.RESERVED,
                        "ownerAdmissionKey": key,
                        "resourceId": identifier,
                    },
                ),
                _create(
                    StateKey(f"IDEM#{key}", "REQUEST"),
                    {
                        "resourceId": identifier,
                        "payloadHash": reservation.digest,
                        TRANSPORT_EXPIRY_ATTRIBUTE: int((at + TRANSPORT_TTL).timestamp()),
                    },
                ),
                *effects,
            )
        )
        return True

    def _activate_invoice(
        self, document: DocumentProgress, key: str, at: datetime
    ) -> tuple[StateOperation, ...]:
        accepted = FiscalStatus.apply(
            Transition(
                FiscalStatus.ADMISSION_PENDING, FiscalStatus.ACCEPTED, TransitionCause.ACTIVATION
            ),
            self._observer,
        )
        return (
            _change(
                document_header_key(document.identifier),
                {"fiscalStatus": accepted},
                {"admissionKey": key, "fiscalStatus": FiscalStatus.ADMISSION_PENDING},
            ),
            *self._record_number(document),
            enqueue_turn(document, at),
            *append_feed(self._store, document, accepted, at),
        )

    def _record_number(self, document: DocumentProgress) -> tuple[StateOperation, ...]:
        header = self.header(document.identifier)
        if header is None:
            raise AdmissionError(UNAVAILABLE)
        match header.attributes:
            case {"seriesKey": str(partition), "sequential": int(sequential)}:
                series = SeriesIdentity.read(partition)
                if series.environment != document.target.environment:
                    raise AdmissionError(UNAVAILABLE)
                number = series.number(sequential)
                if self._store.get_strong(number) is not None:
                    return ()
                return (_create(number, {"documentId": document.identifier}),)
            case _ if (
                "seriesKey" not in header.attributes and "sequential" not in header.attributes
            ):
                return ()
            case _:
                raise AdmissionError(UNAVAILABLE)

    def pending(
        self, admission_key: str, environment: FiscalEnvironment
    ) -> PendingAdmission | None:
        item = self._store.get_strong(admission_state_key(admission_key))
        if item is None or item.attributes.get("state") != AdmissionRecordState.PENDING:
            return None
        identifier = item.attributes.get("resourceId")
        if not isinstance(identifier, str):
            return None
        header = self.header(identifier)
        if item.attributes.get("operation") == CORRECTION_OPERATION:
            return _pending_correction(item, header, identifier, admission_key, environment)
        if header is None or header.attributes.get("admissionKey") != admission_key:
            return None
        match header.attributes:
            case {
                "issuerId": str(issuer),
                "externalId": str(external),
                "fiscalEnvironment": current,
                "fiscalStatus": FiscalStatus.ADMISSION_PENDING,
            } if current == environment:
                deadline = item.attributes.get(DUE_TIME)
                return PendingAdmission(
                    AdmissionTarget(issuer, environment),
                    admission_key,
                    identifier,
                    external,
                    deadline if type(deadline) is int else None,
                )
            case _:
                return None

    def abandon(self, pending: PendingAdmission) -> None:
        key, identifier = pending.admission_key, pending.document_id
        abandoned = AdmissionRecordState.apply(
            Transition(AdmissionRecordState.PENDING, AdmissionRecordState.ABANDONED), self._observer
        )
        if pending.correction is not None:
            self._abandon_correction(pending, abandoned)
            return
        fiscal_abandoned = FiscalStatus.apply(
            Transition(
                FiscalStatus.ADMISSION_PENDING,
                FiscalStatus.ABANDONED,
                TransitionCause.ADMISSION_DECIDED,
            ),
            self._observer,
        )
        credit_release = release_credit(self.header(identifier), pending.target)
        self._store.transact(
            (
                _change(
                    admission_state_key(key),
                    {"state": abandoned},
                    {
                        "state": AdmissionRecordState.PENDING,
                        "resourceId": identifier,
                        DUE_TIME: pending.due_at,
                    },
                    remove=DUE_ATTRIBUTES,
                ),
                StateDelete(
                    business_key(pending.target, pending.external_id),
                    (
                        StateCondition(
                            equal={
                                "state": ReservationState.RESERVED,
                                "ownerAdmissionKey": key,
                                "resourceId": identifier,
                            }
                        ),
                    ),
                ),
                _change(
                    document_header_key(identifier),
                    {"fiscalStatus": fiscal_abandoned},
                    {
                        "admissionKey": key,
                        "fiscalStatus": FiscalStatus.ADMISSION_PENDING,
                    },
                ),
                *credit_release,
            )
        )

    def _abandon_correction(self, pending: PendingAdmission, state: AdmissionRecordState) -> None:
        identity = pending.correction
        if identity is None:
            raise AdmissionError(UNAVAILABLE)
        self._store.transact(
            (
                _change(
                    admission_state_key(pending.admission_key),
                    {"state": state},
                    {
                        "state": AdmissionRecordState.PENDING,
                        "resourceId": pending.document_id,
                        DUE_TIME: pending.due_at,
                    },
                    remove=DUE_ATTRIBUTES,
                ),
                StateDelete(
                    identity.reservation_key,
                    (
                        StateCondition(
                            equal={
                                "state": ReservationState.RESERVED,
                                "ownerAdmissionKey": pending.admission_key,
                                "resourceId": pending.document_id,
                            }
                        ),
                    ),
                ),
                abandon_correction(identity, pending.admission_key, pending.target),
            )
        )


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


def _create(key: StateKey, attributes: dict[str, StateValue]) -> StatePut:
    return StatePut(StateItem(key, attributes), (ABSENT,))


def _change(
    key: StateKey,
    attributes: dict[str, StateValue],
    previous: dict[str, StateScalar],
    *,
    remove: frozenset[str] = frozenset(),
) -> StatePatch:
    return StatePatch(
        key, StateChanges(assign=attributes, remove=remove), (StateCondition(equal=previous),)
    )


def _pending_header(
    request: InvoiceRequest, anchor: AdmissionAnchor, limit: CreditNoteLimit | None
) -> StatePut:
    return _create(
        document_header_key(anchor.document_id),
        {
            **credit_invoice_snapshot(request.payload),
            **(_credit_reference(request, limit) if limit is not None else {}),
            "fiscalStatus": FiscalStatus.ADMISSION_PENDING,
            "fiscalEnvironment": request.scope.environment,
            "issuerId": request.scope.issuer_id,
            "admissionKey": request.admission_key,
            "externalId": request.external_id,
            "activationGeneration": anchor.activation_generation,
            **({"clientId": anchor.client_id} if anchor.client_id is not None else {}),
            "revision": INITIAL_REVISION,
            "seriesKey": request.number.series.partition,
            "sequential": request.number.sequential,
            "issueDate": request.number.issue_date.isoformat(),
        },
    )


def _credit_reference(request: InvoiceRequest, limit: CreditNoteLimit) -> dict[str, StateValue]:
    identifier = request.payload.get(MODIFIED_DOCUMENT_ID)
    if not isinstance(identifier, str):
        raise AdmissionError(UNAVAILABLE)
    return {
        MODIFIED_DOCUMENT_ID: identifier,
        CREDIT_NOTE_CENTS: limit.amounts[RESERVED_CREDIT_CENTS],
        **{
            f"{NOTE_VAT_BASE}{field.removeprefix(RESERVED_VAT_BASE)}": cents
            for field, cents in limit.amounts.items()
            if field.startswith(RESERVED_VAT_BASE)
        },
    }
