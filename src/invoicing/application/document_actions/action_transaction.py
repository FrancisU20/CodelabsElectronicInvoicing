from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from invoicing.application.admission.admission_error import NOT_FOUND, UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_records import (
    admission_state_key,
    document_header_key,
)
from invoicing.application.admission.admission_state import (
    ADMISSION_TIMEOUT,
    TRANSPORT_EXPIRY_ATTRIBUTE,
    TRANSPORT_TTL,
)
from invoicing.application.admission.credit_note_limit import RESERVED_CREDIT_CENTS
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.document_actions.action_kind import ActionKind
from invoicing.application.document_actions.action_request import ActionRequest
from invoicing.application.document_actions.action_state import ActionState
from invoicing.application.document_actions.cancellation_state import (
    CANCELLATION_REFERENCE,
    CANCELLATION_RESERVATION,
    CANCELLATION_STATE,
    CancellationState,
)
from invoicing.application.document_effects import ABSENT, enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import (
    DUE_ATTRIBUTES,
    DUE_PARTITION,
    DUE_TIME,
    due_shard,
    epoch_ms,
)
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.state.state_value import StateScalar, StateValue

DOCUMENT_NOT_CANCELLABLE = "DOCUMENT_NOT_CANCELLABLE"
DOCUMENT_HAS_CREDIT_NOTES = "DOCUMENT_HAS_CREDIT_NOTES"
DOCUMENT_NOT_AUTHORIZED = "DOCUMENT_NOT_AUTHORIZED"
CANCELLATION_RESULT_CONFLICT = "CANCELLATION_RESULT_CONFLICT"
FINAL_CONSUMER_RESTRICTION = date(2026, 1, 1)
CANCELLATION_DAY = 7
ACCEPTANCE_BUSINESS_DAYS = 5
DEBIT_NOTE_TYPE = "05"
ECUADOR = ZoneInfo("America/Guayaquil")


def reserve_operation(
    request: ActionRequest, header: StateItem, payload: dict[str, JsonValue], now: datetime
) -> tuple[StateOperation, ...]:
    revision = payload.get("revision")
    date_received = payload.get("requestedAt")
    if type(revision) is not int or not isinstance(date_received, str):
        raise AdmissionError(UNAVAILABLE)
    deadline, gate = _reserve_gate(request, header, revision, now)
    fields: dict[str, StateValue] = {
        "revision": revision,
        "operation": request.kind,
        "issuerId": request.scope.issuer_id,
        "fiscalEnvironment": request.scope.environment,
        "resourceId": request.document_id,
        "reference": request.external_id,
        "ownerAdmissionKey": request.admission_key,
        "payloadHash": request.digest,
        "requestedAt": date_received,
        "nominalDeadline": deadline.isoformat() if deadline else None,
        "outcome": _optional_string(payload, "outcome"),
        "evidenceRef": _optional_string(payload, "evidenceRef"),
    }
    return (
        _put(request.reservation, {**fields, "state": ReservationState.RESERVED}),
        _put(
            admission_state_key(request.admission_key),
            {
                **fields,
                "state": AdmissionRecordState.PENDING,
                DUE_PARTITION: due_shard(request.scope.environment, request.admission_key),
                DUE_TIME: epoch_ms(now + ADMISSION_TIMEOUT),
            },
        ),
        gate,
    )


def _reserve_gate(
    request: ActionRequest, header: StateItem, revision: int, now: datetime
) -> tuple[date | None, StateOperation]:
    fields = header.attributes
    if (
        fields.get("issuerId") != request.scope.issuer_id
        or fields.get("fiscalEnvironment") != request.scope.environment
    ):
        raise AdmissionError(NOT_FOUND)
    if (
        fields.get("fiscalStatus") != FiscalStatus.AUTHORIZED
        or fields.get("revision") != revision
        or not isinstance(fields.get("authorizedKey"), str)
    ):
        raise AdmissionError(DOCUMENT_NOT_AUTHORIZED)
    base = _authorized_condition(request.scope.issuer_id, request.scope.environment, revision)
    if request.kind is ActionKind.REDELIVERY:
        return None, StateCheck(header.key, (StateCondition(equal=base),))
    if request.kind is ActionKind.CANCELLATION_RESULT:
        if (
            fields.get(CANCELLATION_STATE) != CancellationState.REQUESTED
            or fields.get(CANCELLATION_REFERENCE) != request.external_id
        ):
            raise AdmissionError(CANCELLATION_RESULT_CONFLICT)
        _require_expirable(request, fields, now)
        return None, StateCheck(
            header.key,
            (
                StateCondition(
                    equal={
                        **base,
                        CANCELLATION_STATE: CancellationState.REQUESTED,
                        CANCELLATION_REFERENCE: request.external_id,
                    }
                ),
            ),
        )
    issued = fields.get("issueDate")
    if not isinstance(issued, str):
        raise AdmissionError(UNAVAILABLE)
    _check_cancellation_source(fields, date.fromisoformat(issued))
    return _nominal_deadline(date.fromisoformat(issued)), StatePatch(
        header.key,
        StateChanges(assign={CANCELLATION_RESERVATION: request.admission_key}),
        (
            StateCondition(
                equal={**base, **_cancellation_credit_condition(fields)},
                absent=frozenset({CANCELLATION_STATE, CANCELLATION_RESERVATION}),
            ),
        ),
    )


def _check_cancellation_source(fields: dict[str, StateValue], issued: date) -> None:
    partition = fields.get("seriesKey")
    if not isinstance(partition, str):
        raise AdmissionError(UNAVAILABLE)
    if (
        SeriesIdentity.read(partition).document_type == DocumentFamily.INVOICE
        and issued >= FINAL_CONSUMER_RESTRICTION
    ):
        buyer_type = fields.get("tipoIdentificacionComprador")
        if not isinstance(buyer_type, str):
            raise AdmissionError(UNAVAILABLE)
        if buyer_type == "07":
            raise AdmissionError(DOCUMENT_NOT_CANCELLABLE)
    if CANCELLATION_STATE in fields or CANCELLATION_RESERVATION in fields:
        raise AdmissionError(DOCUMENT_HAS_CREDIT_NOTES)
    _cancellation_credit_condition(fields)


def _cancellation_credit_condition(fields: dict[str, StateValue]) -> dict[str, StateScalar]:
    partition = fields.get("seriesKey")
    if not isinstance(partition, str):
        raise AdmissionError(UNAVAILABLE)
    if SeriesIdentity.read(partition).document_type != DocumentFamily.INVOICE:
        return {}
    if fields.get(RESERVED_CREDIT_CENTS) != 0:
        raise AdmissionError(DOCUMENT_HAS_CREDIT_NOTES)
    return {RESERVED_CREDIT_CENTS: 0}


def _require_expirable(
    request: ActionRequest, fields: dict[str, StateValue], now: datetime
) -> None:
    if request.payload.get("outcome") != CancellationState.EXPIRED:
        return
    partition = fields.get("seriesKey")
    if not isinstance(partition, str) or SeriesIdentity.read(partition).document_type not in {
        DocumentFamily.CREDIT_NOTE,
        DEBIT_NOTE_TYPE,
    }:
        raise AdmissionError(CANCELLATION_RESULT_CONFLICT)

    requested_at = fields.get("cancellationRequestedAt")
    if not isinstance(requested_at, str):
        raise AdmissionError(CANCELLATION_RESULT_CONFLICT)
    requested = datetime.fromisoformat(requested_at).astimezone(ECUADOR).date()
    earliest = _weekday_deadline(requested, ACCEPTANCE_BUSINESS_DAYS)
    if now.astimezone(ECUADOR).date() <= earliest:
        raise AdmissionError(CANCELLATION_RESULT_CONFLICT)


def _weekday_deadline(start: date, remaining: int) -> date:
    if remaining == 0:
        return start
    following = start + timedelta(days=1)
    return _weekday_deadline(following, remaining - int(following.weekday() < 5))


def activate_operation(store: StateStore, state: ActionState, key: StateKey, now: datetime) -> None:
    condition = _owned_reservation(state)
    admission = StatePatch(
        admission_state_key(state.owner),
        StateChanges(assign={"state": AdmissionRecordState.ACTIVE}, remove=DUE_ATTRIBUTES),
        (
            StateCondition(
                equal={"state": AdmissionRecordState.PENDING, "resourceId": state.document_id}
            ),
        ),
    )
    reservation = StatePatch(
        key, StateChanges(assign={"state": ReservationState.ACTIVE}), (condition,)
    )
    transport = _put(
        StateKey(f"IDEM#{state.owner}", "REQUEST"),
        {
            "resourceId": state.document_id,
            "payloadHash": state.digest,
            TRANSPORT_EXPIRY_ATTRIBUTE: int((now + TRANSPORT_TTL).timestamp()),
        },
    )
    store.transact((admission, reservation, transport, *_effects(state, now)))


def _effects(state: ActionState, now: datetime) -> tuple[StateOperation, ...]:
    progress = DocumentProgress(state.target, state.document_id, state.revision)
    if state.kind is ActionKind.REDELIVERY:
        return (_delivery(progress, state.reference, DeliveryOperation.REDELIVERY, now),)
    header = document_header_key(state.document_id)
    base = _authorized_condition(state.target.issuer_id, state.target.environment, state.revision)
    if state.kind is ActionKind.CANCELLATION:
        requested = StatePatch(
            header,
            StateChanges(
                assign={
                    CANCELLATION_STATE: CancellationState.REQUESTED,
                    CANCELLATION_REFERENCE: state.reference,
                    "cancellationRequestedAt": state.requested_at,
                },
                remove=frozenset({CANCELLATION_RESERVATION}),
            ),
            (StateCondition(equal={**base, CANCELLATION_RESERVATION: state.owner}),),
        )
        return (requested,)
    if state.outcome is None or state.evidence is None:
        raise AdmissionError(UNAVAILABLE)
    outcome = StatePatch(
        header,
        StateChanges(
            assign={CANCELLATION_STATE: state.outcome, "cancellationEvidenceRef": state.evidence}
        ),
        (
            StateCondition(
                equal={
                    **base,
                    CANCELLATION_REFERENCE: state.reference,
                    CANCELLATION_STATE: CancellationState.REQUESTED,
                }
            ),
        ),
    )
    if state.outcome != CancellationState.CONFIRMED:
        return (outcome,)
    return (outcome, _delivery(progress, state.reference, DeliveryOperation.CANCELLATION, now))


def abandon_operation(store: StateStore, state: ActionState, key: StateKey) -> None:
    primary = StatePatch(
        admission_state_key(state.owner),
        StateChanges(assign={"state": AdmissionRecordState.ABANDONED}, remove=DUE_ATTRIBUTES),
        (StateCondition(equal={"state": AdmissionRecordState.PENDING}),),
    )
    delete = StateDelete(key, (_owned_reservation(state),))
    if state.kind is not ActionKind.CANCELLATION:
        store.transact((primary, delete))
        return
    release = StatePatch(
        document_header_key(state.document_id),
        StateChanges(remove=frozenset({CANCELLATION_RESERVATION})),
        (StateCondition(equal={CANCELLATION_RESERVATION: state.owner}),),
    )
    store.transact((primary, delete, release))


def _owned_reservation(state: ActionState) -> StateCondition:
    return StateCondition(
        equal={
            "state": ReservationState.RESERVED,
            "ownerAdmissionKey": state.owner,
            "payloadHash": state.digest,
        }
    )


def _authorized_condition(issuer: str, environment: str, revision: int) -> dict[str, StateScalar]:
    return {
        "issuerId": issuer,
        "fiscalEnvironment": environment,
        "fiscalStatus": FiscalStatus.AUTHORIZED,
        "revision": revision,
    }


def _delivery(
    progress: DocumentProgress, reference: str, operation: DeliveryOperation, at: datetime
) -> StatePut:
    intent = enqueue_turn(progress, at, operation=operation)
    return _put(
        intent.key,
        {
            **intent.state_item.attributes,
            "deliveryRequestId": f"{operation.value.lower()}-{reference}",
        },
    )


def _optional_string(payload: dict[str, JsonValue], field: str) -> str | None:
    value = payload.get(field)
    return value if isinstance(value, str) else None


def _nominal_deadline(issued: date) -> date:
    following_month = 1 if issued.month == 12 else issued.month + 1
    return date(issued.year + int(following_month == 1), following_month, CANCELLATION_DAY)


def _put(key: StateKey, fields: dict[str, StateValue]) -> StatePut:
    return StatePut(StateItem(key, fields), (ABSENT,))
