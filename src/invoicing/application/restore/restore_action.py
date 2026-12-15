from dataclasses import replace

from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_records import (
    admission_state_key,
    document_header_key,
)
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.document_actions.action_kind import ActionKind
from invoicing.application.document_actions.action_request import ActionRequest
from invoicing.application.document_actions.action_state import ActionState
from invoicing.application.document_actions.action_transaction import (
    activate_operation,
    reserve_operation,
)
from invoicing.application.restore.plan_line import PlanLine
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_store import StateStore


def confirmed_action(
    scope: AdmissionScope, line: PlanLine, anchor: AdmissionAnchor, payload: dict[str, JsonValue]
) -> ActionRequest:
    if not anchor.operation:
        raise ValueError("Missing action kind")
    kind = ActionKind(anchor.operation)
    content = {
        field: value for field, value in payload.items() if field not in ("requestedAt", "revision")
    }
    action = ActionRequest.read(scope, line.document_id, kind, line.admission_key, content)
    if action.digest != line.digest or action.business_reference != anchor.business_reference:
        raise ValueError("Incompatible action payload")
    return replace(action, admission_key=line.admission_key)


def restore_action(
    store: StateStore, request: ActionRequest, line: PlanLine, payload: dict[str, JsonValue]
) -> None:
    reference = store.get_strong(request.reservation)
    if reference is None:
        header = store.get_strong(document_header_key(request.document_id))
        if not header:
            raise ValueError("Missing action document")
        store.transact(reserve_operation(request, header, payload, line.at))
        reference = store.get_strong(request.reservation)
    if not reference:
        raise ValueError("Missing action reference")
    state = ActionState.read(reference)
    admission = store.get_strong(admission_state_key(line.admission_key))
    _verify_action(state, request, payload, admission)
    if state.status == ReservationState.RESERVED:
        activate_operation(store, state, request.reservation, line.at)


def _verify_action(
    state: ActionState,
    request: ActionRequest,
    payload: dict[str, JsonValue],
    admission: StateItem | None,
) -> None:
    _verify_admission(admission, state)
    if (
        state.owner != request.admission_key
        or state.digest != request.digest
        or state.revision != payload.get("revision")
        or state.target != request.scope.target
        or state.document_id != request.document_id
        or state.reference != request.external_id
        or state.kind != request.kind
        or state.outcome != payload.get("outcome")
        or state.evidence != payload.get("evidenceRef")
    ):
        raise ValueError("Incompatible action reference")


def _verify_admission(admission: StateItem | None, state: ActionState) -> None:
    expected = (
        AdmissionRecordState.PENDING
        if state.status == ReservationState.RESERVED
        else AdmissionRecordState.ACTIVE
    )
    required = {
        "resourceId": state.document_id,
        "operation": state.kind,
        "ownerAdmissionKey": state.owner,
        "issuerId": state.target.issuer_id,
        "fiscalEnvironment": state.target.environment,
        "state": expected,
        "revision": state.revision,
        "payloadHash": state.digest,
        "reference": state.reference,
    }
    if not admission or not required.items() <= admission.attributes.items():
        raise ValueError("Incompatible action admission")
