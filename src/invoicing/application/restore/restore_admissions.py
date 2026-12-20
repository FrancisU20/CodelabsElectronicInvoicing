from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import cast

from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_journal import AdmissionJournal, admission_prefix
from invoicing.application.admission.admission_records import (
    admission_state_key,
    batch_header_key,
    batch_reference_key,
    business_key,
    document_header_key,
)
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_content import batch_entries
from invoicing.application.admission.batch_request import BATCH_OPERATION, BatchRequest
from invoicing.application.admission.batch_rows import BatchRows
from invoicing.application.admission.business_reservation import BusinessReservation
from invoicing.application.admission.correction_identity import (
    CORRECTION_OPERATION,
    CorrectionIdentity,
)
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.invoice_request import (
    MODIFIED_DATE,
    MODIFIED_NUMBER,
    OPERATIONS,
    InvoiceRequest,
)
from invoicing.application.admission.manifest_admission import manifest_destination
from invoicing.application.admission.modified_document_reference import note_reservation
from invoicing.application.admission.prepare_correction import correction_digest
from invoicing.application.document_actions.action_kind import ActionKind
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.restore.plan_line import PlanLine
from invoicing.application.restore.restore_action import confirmed_action, restore_action
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.application.signing.issuer_profile import load_issuer_profile, read_invoice_issuer
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.domain.hashing.payload_hash import payload_hash
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.reservation_state import ReservationState
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore

NOTE_FAMILIES = (DocumentFamily.CREDIT_NOTE, DocumentFamily.DEBIT_NOTE)


class RestoreAdmissions:
    def __init__(
        self, store: StateStore, objects: ObjectStore, observer: TransitionObserver
    ) -> None:
        self._store = store
        self._objects = objects
        self._journal = AdmissionJournal(objects)
        self._state = AdmissionState(store, observer)

    def __call__(self, target: AdmissionTarget, line: PlanLine) -> None:
        self._reconcile(target, line, verify_only=False)

    def verify_owner(self, target: AdmissionTarget, line: PlanLine) -> None:
        self._reconcile(target, line, verify_only=True)

    def _reconcile(self, target: AdmissionTarget, line: PlanLine, *, verify_only: bool) -> None:
        anchor = self._evidence(target, line)
        if anchor.operation == CORRECTION_OPERATION or anchor.operation in ActionKind:
            return
        external = anchor.business_reference
        if not external or anchor.operation not in (*OPERATIONS.values(), BATCH_OPERATION):
            raise ValueError("Unsupported admission operation or missing business key")
        reference = batch_reference_key if anchor.operation == BATCH_OPERATION else business_key
        key = reference(target, external)
        reservation = self._state.reservation_for(key)
        if anchor.custody.archived and (
            reservation is None
            or reservation.owner != line.admission_key
            or reservation.state != ReservationState.ACTIVE
        ):
            raise ValueError("Historical custody requires an active reservation")
        if not verify_only and reservation is not None and reservation.owner != line.admission_key:
            self._release_previous(target, key, reservation)
            reservation = None
        if not verify_only and reservation is None:
            self._recreate(target, line, anchor)
            reservation = self._state.reservation_for(key)
        if reservation is None or (
            reservation.owner != line.admission_key
            or reservation.document_id != line.document_id
            or reservation.digest != line.digest
        ):
            raise ValueError("Incompatible restored reservation")
        if self._pending(target, anchor, reservation):
            if verify_only:
                raise ValueError("Unactivated reservation")
            self._state.activate(target, external, reservation, line.at)

    def _release_previous(
        self, target: AdmissionTarget, key: StateKey, reservation: BusinessReservation
    ) -> None:
        owner = reservation.owner
        if not owner or "/" in owner:
            raise ValueError("Invalid reservation owner")
        decision = self._journal.decision(target, owner)
        if reservation.state != ReservationState.RESERVED:
            raise ValueError("Incompatible restored reservation")
        if not decision or decision.outcome not in (
            DecisionOutcome.ABANDONED,
            DecisionOutcome.SUPERSEDED,
        ):
            raise ValueError("Unresolved admission owner")
        pending = self._state.pending(owner, target.environment)
        if (
            not pending
            or pending.reservation_key != key
            or pending.document_id != reservation.document_id
            or pending.due_at is None
        ):
            raise ValueError("Inconsistent pending owner")
        self._state.abandon(pending, superseded=decision.outcome == DecisionOutcome.SUPERSEDED)

    def _evidence(self, target: AdmissionTarget, line: PlanLine) -> AdmissionAnchor:
        key = line.admission_key
        expected = AdmissionDecision(
            DecisionOutcome.COMMITTED, line.document_id, line.digest, line.at
        )
        if (
            line.decision_key != f"{admission_prefix(target, key)}/decision.json"
            or self._journal.decision(target, key) != expected
        ):
            raise ValueError("Unconfirmed restore decision")
        anchor = self._journal.anchor(target, key)
        if not anchor or anchor.document_id != line.document_id or anchor.digest != line.digest:
            raise ValueError("Anchor does not match decision")
        return anchor

    def _pending(
        self, target: AdmissionTarget, anchor: AdmissionAnchor, reservation: BusinessReservation
    ) -> bool:
        key = batch_header_key if anchor.operation == BATCH_OPERATION else document_header_key
        header = self._store.get_strong(key(anchor.document_id))
        if header is None or CustodyPolicy.read_evidence(header.attributes) != anchor.custody:
            raise ValueError("Inconsistent restored custody")
        admission = self._store.get_strong(admission_state_key(reservation.owner))
        if not admission or (
            admission.attributes.get("resourceId") != anchor.document_id
            or admission.attributes.get("operation") != anchor.operation
            or admission.attributes.get("issuerId") != target.issuer_id
            or admission.attributes.get("fiscalEnvironment") != target.environment
        ):
            raise ValueError("Inconsistent restored admission")
        if admission.attributes.get("state") == AdmissionRecordState.ACTIVE:
            if reservation.state != ReservationState.ACTIVE:
                raise ValueError("Inactive restored reservation")
            return False
        pending = self._state.pending(reservation.owner, target.environment)
        if not pending or (
            pending.target != target
            or pending.external_id != anchor.business_reference
            or reservation.state != ReservationState.RESERVED
        ):
            raise ValueError("Incomplete pending admission")
        return True

    def _recreate(self, target: AdmissionTarget, line: PlanLine, anchor: AdmissionAnchor) -> None:
        scope = self._scope(target, anchor)
        payload = self._journal.payload(target, line.admission_key, line.document_id)
        request = (
            self._batch(scope, line, payload)
            if anchor.operation == BATCH_OPERATION
            else _individual(scope, line, payload)
        )
        if (
            request.digest != anchor.digest
            or request.business_reference != anchor.business_reference
            or request.operation != anchor.operation
        ):
            raise ValueError("Payload does not match admission")
        limit = (
            note_reservation(self._store, request)
            if isinstance(request, InvoiceRequest) and request.family in NOTE_FAMILIES
            else None
        )
        self._state.reserve(request, anchor, line.at, credit_limit=limit, restoring=True)

    def _scope(self, target: AdmissionTarget, anchor: AdmissionAnchor) -> AdmissionScope:
        if not anchor.client_id:
            raise ValueError("Missing admission client")
        issuer = read_invoice_issuer(load_issuer_profile(self._store, target))
        return AdmissionScope(
            target.issuer_id,
            anchor.client_id,
            target.environment,
            anchor.activation_generation,
            issuer.ruc,
            anchor.custody,
        )

    def restore_reference(
        self,
        target: AdmissionTarget,
        line: PlanLine,
        *,
        prior: Callable[[DocumentProgress], None] | None = None,
    ) -> None:
        anchor = self._evidence(target, line)
        if anchor.operation == BATCH_OPERATION:
            self.verify_owner(target, line)
            return
        if anchor.operation in OPERATIONS.values():
            return
        scope = self._scope(target, anchor)
        payload = self._journal.payload(target, line.admission_key, line.document_id)
        if prior and not self._store.get_strong(admission_state_key(line.admission_key)):
            revision = (
                anchor.base_revision
                if anchor.operation == CORRECTION_OPERATION
                else payload.get("revision")
            )
            if type(revision) is not int or revision < 1:
                raise ValueError("Missing prior revision")
            prior(DocumentProgress(target, line.document_id, revision))
        if anchor.operation == CORRECTION_OPERATION:
            self._correction(scope, line, anchor, payload)
            return
        request = confirmed_action(scope, line, anchor, payload)
        restore_action(self._store, request, line, payload)

    def _correction(
        self,
        scope: AdmissionScope,
        line: PlanLine,
        anchor: AdmissionAnchor,
        payload: dict[str, JsonValue],
    ) -> None:
        if not anchor.business_reference or not anchor.base_revision or anchor.base_revision < 1:
            raise ValueError("Missing correction identity")
        identity = CorrectionIdentity(
            line.document_id, anchor.business_reference, anchor.base_revision
        )
        document = _individual(scope, line, payload)
        digest = correction_digest(document, identity)
        if digest != line.digest:
            raise ValueError("Incompatible correction payload")
        reservation = self._state.reservation_for(identity.reservation_key)
        if reservation is None:
            request = replace(document, correction=identity, digest=digest)
            self._state.reserve(request, anchor, line.at)
            reservation = self._state.reservation_for(identity.reservation_key)
        if not reservation or (
            reservation.owner != line.admission_key
            or reservation.document_id != line.document_id
            or reservation.digest != digest
            or reservation.correction != identity
        ):
            raise ValueError("Incompatible correction reference")
        if self._pending(scope.target, anchor, reservation):
            self._state.activate(
                scope.target, identity.reference, reservation, line.at, corrected_payload=payload
            )

    def _batch(
        self, scope: AdmissionScope, line: PlanLine, payload: dict[str, JsonValue]
    ) -> BatchRequest:
        family = DocumentFamily(str(payload.get("documentType")))
        external = payload.get("batchExternalId")
        if not isinstance(external, str):
            raise ValueError("Missing batch reference")
        destination = manifest_destination(scope.target, line.document_id)
        entries = batch_entries(self._objects, payload, destination)
        rows = BatchRows(scope, family)
        digest = rows.digest(
            (cast(PayloadValue, row) for row, _ in entries), BATCH_OPERATION, inline=False
        )
        return BatchRequest(
            scope, line.admission_key, external, family, digest, payload, rows.count
        )


def _individual(
    scope: AdmissionScope, line: PlanLine, payload: dict[str, JsonValue]
) -> InvoiceRequest:
    family = DocumentFamily(str(payload.get("documentType")))
    external = payload.get("externalId")
    issued = payload.get("fechaEmision")
    if not isinstance(external, str) or not isinstance(issued, str):
        raise ValueError("Missing document identity")
    fields = {**payload, "fechaEmision": date.fromisoformat(issued).strftime("%d/%m/%Y")}
    number = InvoiceNumber.read(scope, fields, family)
    derived = (MODIFIED_NUMBER, MODIFIED_DATE) if family in NOTE_FAMILIES else ()
    body = {key: cast(PayloadValue, value) for key, value in payload.items() if key not in derived}
    digest = payload_hash(OPERATIONS[family], scope.environment, scope.issuer_id, body)
    return InvoiceRequest(scope, line.admission_key, external, digest, payload, number)
