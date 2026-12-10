from datetime import datetime, timedelta
from secrets import randbits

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
from invoicing.application.admission.invoice_request import INVOICE_OPERATION, InvoiceRequest
from invoicing.application.admission.pending_admission import PendingAdmission
from invoicing.application.due_index import (
    DUE_ATTRIBUTES,
    DUE_PARTITION,
    DUE_TIME,
    due_shard,
    epoch_ms,
)
from invoicing.domain.feed_sequence import encode_feed_sequence
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.domain.ulid import ULID_ENTROPY_BITS, encode_ulid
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

ABSENT = StateCondition(item_exists=False)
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
        stored = self._store.get_strong(business_key(target, external_id))
        if stored is None:
            return None
        match stored.attributes:
            case {
                "ownerAdmissionKey": str(owner),
                "resourceId": str(identifier),
                "payloadHash": str(digest),
                "state": str(state),
            } if state in {ReservationState.RESERVED, ReservationState.ACTIVE}:
                return BusinessReservation(owner, identifier, digest, ReservationState(state))
            case _:
                raise AdmissionError(UNAVAILABLE)

    def reserve(self, request: InvoiceRequest, anchor: AdmissionAnchor, at: datetime) -> None:
        key, identifier = request.admission_key, anchor.document_id
        self._store.transact(
            (
                _create(
                    admission_state_key(key),
                    {
                        "state": AdmissionRecordState.PENDING,
                        "resourceId": identifier,
                        "operation": INVOICE_OPERATION,
                        DUE_PARTITION: due_shard(request.scope.environment, key),
                        DUE_TIME: epoch_ms(at + ADMISSION_TIMEOUT),
                    },
                ),
                _create(
                    business_key(request.scope.target, request.external_id),
                    {
                        "state": ReservationState.RESERVED,
                        "resourceId": identifier,
                        "ownerAdmissionKey": key,
                        "payloadHash": anchor.digest,
                    },
                ),
                _pending_header(request, anchor),
            )
        )

    def activate(
        self,
        target: AdmissionTarget,
        external_id: str,
        reservation: BusinessReservation,
        at: datetime,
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
        accepted = FiscalStatus.apply(
            Transition(
                FiscalStatus.ADMISSION_PENDING, FiscalStatus.ACCEPTED, TransitionCause.ACTIVATION
            ),
            self._observer,
        )
        self._store.transact(
            (
                _change(
                    admission_state_key(key),
                    {"state": activated},
                    {
                        "state": AdmissionRecordState.PENDING,
                        "resourceId": identifier,
                    },
                    remove=DUE_ATTRIBUTES,
                ),
                _change(
                    business_key(target, external_id),
                    {"state": reserved},
                    {
                        "state": ReservationState.RESERVED,
                        "ownerAdmissionKey": key,
                        "resourceId": identifier,
                    },
                ),
                _change(
                    document_header_key(identifier),
                    {"fiscalStatus": accepted},
                    {
                        "admissionKey": key,
                        "fiscalStatus": FiscalStatus.ADMISSION_PENDING,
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
                _intent(target, identifier, at),
                *self._feed(target, identifier, at),
            )
        )
        return True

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
        fiscal_abandoned = FiscalStatus.apply(
            Transition(
                FiscalStatus.ADMISSION_PENDING,
                FiscalStatus.ABANDONED,
                TransitionCause.ADMISSION_DECIDED,
            ),
            self._observer,
        )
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
            )
        )

    def _feed(
        self, target: AdmissionTarget, document_id: str, at: datetime
    ) -> tuple[StateOperation, StateOperation]:
        partition = f"FEED#{target.environment}#{target.issuer_id}"
        head = StateKey(partition, "HEAD")
        current = self._store.get_strong(head)
        previous = current.attributes.get("lastSeq") if current is not None else 0
        if type(previous) is not int:
            raise AdmissionError(UNAVAILABLE)
        condition = ABSENT if current is None else StateCondition(equal={"lastSeq": previous})
        sequence = previous + 1
        event = StateItem(
            StateKey(partition, encode_feed_sequence(sequence)),
            {
                "eventId": encode_ulid(at, randbits(ULID_ENTROPY_BITS)),
                "seq": sequence,
                "documentId": document_id,
                "fiscalStatus": FiscalStatus.ACCEPTED,
                "revision": INITIAL_REVISION,
            },
        )
        return StatePut(StateItem(head, {"lastSeq": sequence}), (condition,)), StatePut(
            event, (ABSENT,)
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


def _pending_header(request: InvoiceRequest, anchor: AdmissionAnchor) -> StatePut:
    return _create(
        document_header_key(anchor.document_id),
        {
            "fiscalStatus": FiscalStatus.ADMISSION_PENDING,
            "fiscalEnvironment": request.scope.environment,
            "issuerId": request.scope.issuer_id,
            "admissionKey": request.admission_key,
            "externalId": request.external_id,
            "activationGeneration": anchor.activation_generation,
            "revision": INITIAL_REVISION,
        },
    )


def _intent(target: AdmissionTarget, document_id: str, at: datetime) -> StatePut:
    intent_id = encode_ulid(at, randbits(ULID_ENTROPY_BITS))
    record = StateItem(
        StateKey(f"DOC#{document_id}", f"INTENT#{intent_id}"),
        {
            "intentId": intent_id,
            "issuerId": target.issuer_id,
            "resourceId": document_id,
            "fiscalEnvironment": target.environment,
            "revision": INITIAL_REVISION,
            "operation": INVOICE_OPERATION,
            "state": IntentStatus.PENDING,
            DUE_PARTITION: due_shard(target.environment, intent_id),
            DUE_TIME: epoch_ms(at),
            "version": 0,
            "publishCount": 0,
        },
    )
    return StatePut(record, (ABSENT,))
