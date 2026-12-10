from datetime import datetime, timedelta
from hashlib import sha256
from secrets import randbits

from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_record_state import AdmissionRecordState
from invoicing.application.admission.admission_records import (
    INITIAL_REVISION,
    admission_state_key,
    business_key,
    document_header_key,
)
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.admission.invoice_request import INVOICE_OPERATION, InvoiceRequest
from invoicing.application.admission.reservation_state import ReservationState
from invoicing.domain.feed_sequence import encode_feed_sequence
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.domain.ulid import ULID_ENTROPY_BITS, encode_ulid
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.state.state_value import StateScalar, StateValue

ABSENT = StateCondition(item_exists=False)
TRANSPORT_TTL = timedelta(days=30)
TRANSPORT_EXPIRY_ATTRIBUTE = "expiresAt"
DUE_SHARDS = 16


class AdmissionState:
    def __init__(self, store: StateStore) -> None:
        self._store = store

    def header(self, identifier: str) -> StateItem | None:
        return self._store.get_strong(document_header_key(identifier))

    def reservation(self, scope: AdmissionScope, external_id: str) -> BusinessReservation | None:
        stored = self._store.get_strong(business_key(scope, external_id))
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

    def reserve(self, request: InvoiceRequest, anchor: AdmissionAnchor) -> None:
        key, identifier = request.admission_key, anchor.document_id
        self._store.transact(
            (
                _create(
                    admission_state_key(key),
                    {
                        "state": AdmissionRecordState.PENDING,
                        "resourceId": identifier,
                        "operation": INVOICE_OPERATION,
                    },
                ),
                _create(
                    business_key(request.scope, request.external_id),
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
        scope: AdmissionScope,
        external_id: str,
        reservation: BusinessReservation,
        at: datetime,
    ) -> None:
        identifier, key = reservation.document_id, reservation.owner
        admission = self._store.get_strong(admission_state_key(key))
        if (
            admission is not None
            and admission.attributes.get("state") == AdmissionRecordState.ACTIVE
        ):
            if admission.attributes.get("resourceId") != identifier:
                raise AdmissionError(UNAVAILABLE)
            return
        self._store.transact(
            (
                _change(
                    admission_state_key(key),
                    {"state": AdmissionRecordState.ACTIVE},
                    {
                        "state": AdmissionRecordState.PENDING,
                        "resourceId": identifier,
                    },
                ),
                _change(
                    business_key(scope, external_id),
                    {"state": ReservationState.ACTIVE},
                    {
                        "state": ReservationState.RESERVED,
                        "ownerAdmissionKey": key,
                        "resourceId": identifier,
                    },
                ),
                _change(
                    document_header_key(identifier),
                    {"fiscalStatus": FiscalStatus.ACCEPTED},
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
                _intent(scope, identifier, at),
                *self._feed(scope, identifier, at),
            )
        )

    def _feed(
        self, scope: AdmissionScope, document_id: str, at: datetime
    ) -> tuple[StateOperation, StateOperation]:
        partition = f"FEED#{scope.environment}#{scope.issuer_id}"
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
    key: StateKey, attributes: dict[str, StateValue], previous: dict[str, StateScalar]
) -> StatePatch:
    return StatePatch(key, StateChanges(assign=attributes), (StateCondition(equal=previous),))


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


def _intent(scope: AdmissionScope, document_id: str, at: datetime) -> StatePut:
    intent_id = encode_ulid(at, randbits(ULID_ENTROPY_BITS))
    shard = int(sha256(intent_id.encode()).hexdigest()[:8], 16) % DUE_SHARDS
    record = StateItem(
        StateKey(f"DOC#{document_id}", f"INTENT#{intent_id}"),
        {
            "intentId": intent_id,
            "issuerId": scope.issuer_id,
            "resourceId": document_id,
            "fiscalEnvironment": scope.environment,
            "revision": INITIAL_REVISION,
            "operation": INVOICE_OPERATION,
            "state": IntentStatus.PENDING,
            "dueShard": f"DUE#{scope.environment}#{shard:02d}",
            "dueAt": int(at.timestamp() * 1_000),
        },
    )
    return StatePut(record, (ABSENT,))
