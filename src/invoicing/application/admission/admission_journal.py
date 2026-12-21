import json
from dataclasses import replace
from datetime import UTC, datetime

from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_error import (
    IN_PROGRESS,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_records import INITIAL_REVISION
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_content import row_payload
from invoicing.application.admission.batch_request import BatchRequest
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.application.admission.retention_window import INITIAL_RETENTION
from invoicing.application.document_actions.action_request import ActionRequest
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_item import StateItem

ANCHOR_TAG = "confirmed"


class AdmissionJournal:
    def __init__(self, objects: ObjectStore, clock: Clock | None = None) -> None:
        self._clock = clock
        self._objects = objects

    def _now(self) -> datetime:
        return self._clock.now() if self._clock else datetime.now(UTC)

    def anchor(self, target: AdmissionTarget, key: str) -> AdmissionAnchor | None:
        stored = self._objects.get(f"{admission_prefix(target, key)}/anchor.json")
        if stored is None:
            return None
        record = _record(stored.content)
        if not isinstance(record, dict):
            raise AdmissionError(UNAVAILABLE)
        match record:
            case {
                "id": str(identifier),
                "hash": str(digest),
                "activationGeneration": int(generation),
            } if type(generation) is int:
                client = record.get("clientId")
                reference = record.get("businessKey")
                operation = record.get("operation")
                revision = record.get("baseRevision")
                return AdmissionAnchor(
                    identifier,
                    digest,
                    generation,
                    client if isinstance(client, str) else None,
                    reference if isinstance(reference, str) else None,
                    operation if isinstance(operation, str) else None,
                    revision if type(revision) is int else None,
                    _custody(record),
                )
            case _:
                raise AdmissionError(UNAVAILABLE)

    def payload(
        self,
        target: AdmissionTarget,
        key: str,
        document_id: str,
        *,
        header: StateItem | None = None,
    ) -> dict[str, JsonValue]:
        if header is not None and "batchId" in header.attributes:
            if header.attributes.get("admissionKey") != key:
                raise AdmissionError(UNAVAILABLE)
            if header.attributes.get("revision") == INITIAL_REVISION:
                return self._batch_payload(target, document_id, header)
        stored = self._objects.get(f"{admission_prefix(target, key)}/anchor.json")
        if stored is None:
            raise AdmissionError(UNAVAILABLE)
        match _record(stored.content):
            case {
                "id": identifier,
                "issuerId": issuer,
                "fiscalEnvironment": environment,
                "payload": dict(payload),
            } if (
                identifier == document_id
                and issuer == target.issuer_id
                and environment == target.environment
            ):
                return payload
            case _:
                raise AdmissionError(UNAVAILABLE)

    def _batch_payload(
        self, target: AdmissionTarget, document_id: str, header: StateItem
    ) -> dict[str, JsonValue]:
        owner = header.attributes.get("admissionKey")
        if not isinstance(owner, str):
            raise AdmissionError(UNAVAILABLE)
        batch = header.attributes.get("batchId")
        position = header.attributes.get("batchPosition")
        if not isinstance(batch, str) or type(position) is not int:
            raise AdmissionError(UNAVAILABLE)
        if row_document_id(batch, position) != document_id:
            raise AdmissionError(UNAVAILABLE)
        payload = self.payload(target, owner, batch)
        return row_payload(self._objects, payload, target, header)

    def create_anchor(
        self, request: InvoiceRequest | ActionRequest | BatchRequest, identifier: str
    ) -> AdmissionAnchor:
        correction = request.correction if isinstance(request, InvoiceRequest) else None
        generation = request.scope.activation_generation
        record: JsonValue = {
            "id": identifier,
            "operation": request.operation,
            "businessKey": request.business_reference,
            **({"baseRevision": correction.base_revision} if correction is not None else {}),
            "hash": request.digest,
            "payload": request.payload,
            "fiscalEnvironment": request.scope.environment,
            "issuerId": request.scope.issuer_id,
            "clientId": request.scope.client_id,
            "activationGeneration": generation,
            **request.scope.custody.fields(),
        }
        key = f"{admission_prefix(request.scope.target, request.admission_key)}/anchor.json"
        try:
            self._objects.put_if_absent(
                key,
                canonical_json_bytes(record),
                tags={ANCHOR_TAG: "false"},
                retain_until=self._now() + INITIAL_RETENTION,
            )
        except PreconditionFailed:
            existing = self.anchor(request.scope.target, request.admission_key)
            if existing is None:
                raise AdmissionError(IN_PROGRESS) from None
            return existing
        return AdmissionAnchor(
            identifier,
            request.digest,
            generation,
            request.scope.client_id,
            request.business_reference,
            request.operation,
            correction.base_revision if correction else None,
            request.scope.custody,
        )

    def decision(self, target: AdmissionTarget, key: str) -> AdmissionDecision | None:
        stored = self._objects.get(f"{admission_prefix(target, key)}/decision.json")
        if stored is None:
            return None
        match _record(stored.content):
            case {
                "outcome": DecisionOutcome.COMMITTED,
                "id": str(identifier),
                "hash": str(digest),
                "at": str(at),
            }:
                return AdmissionDecision(
                    DecisionOutcome.COMMITTED, identifier, digest, _instant(at)
                )
            case {
                "outcome": DecisionOutcome.SUPERSEDED,
                "winnerId": str(identifier),
                "at": str(at),
            }:
                return AdmissionDecision(
                    DecisionOutcome.SUPERSEDED, identifier, decided_at=_instant(at)
                )
            case {"outcome": DecisionOutcome.ABANDONED, "at": str(at)}:
                return AdmissionDecision(DecisionOutcome.ABANDONED, decided_at=_instant(at))
            case {"outcome": DecisionOutcome.SUPERSEDED, "winnerId": str(identifier)}:
                return AdmissionDecision(DecisionOutcome.SUPERSEDED, identifier)
            case {"outcome": DecisionOutcome.ABANDONED}:
                return AdmissionDecision(DecisionOutcome.ABANDONED)
            case _:
                raise AdmissionError(UNAVAILABLE)

    def record(
        self, target: AdmissionTarget, admission_key: str, decision: AdmissionDecision
    ) -> AdmissionDecision:
        key = f"{admission_prefix(target, admission_key)}/decision.json"
        if decision.outcome != DecisionOutcome.COMMITTED and not decision.decided_at:
            decision = replace(decision, decided_at=self._now())
        try:
            self._objects.put_if_absent(
                key,
                canonical_json_bytes(_decision_record(decision)),
                retain_until=self._now() + INITIAL_RETENTION,
            )
        except PreconditionFailed:
            existing = self.decision(target, admission_key)
            if existing is None:
                raise AdmissionError(IN_PROGRESS) from None
            return existing
        return decision

    def mark_confirmed(self, target: AdmissionTarget, admission_key: str) -> None:
        stored = self._objects.get(f"{admission_prefix(target, admission_key)}/anchor.json")
        if stored is not None and stored.tags.get(ANCHOR_TAG) != "true":
            self._objects.set_tags(stored.reference, {**stored.tags, ANCHOR_TAG: "true"})


def admission_prefix(target: AdmissionTarget, admission_key: str) -> str:
    return f"admissions/{target.environment}/{target.issuer_id}/{admission_key}"


def _custody(fields: dict[str, JsonValue]) -> CustodyPolicy:
    try:
        return CustodyPolicy.read_evidence(fields)
    except ValueError:
        raise AdmissionError(UNAVAILABLE) from None


def _record(content: bytes) -> JsonValue:
    try:
        record: JsonValue = json.loads(content)
    except ValueError:
        raise AdmissionError(UNAVAILABLE) from None
    return record


def _instant(value: str) -> datetime:
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        raise AdmissionError(UNAVAILABLE) from None
    if instant.utcoffset() is None:
        raise AdmissionError(UNAVAILABLE)
    return instant


def _decision_record(decision: AdmissionDecision) -> JsonValue:
    if not decision.decided_at:
        raise ValueError("Missing decision timestamp")
    if decision.outcome == DecisionOutcome.SUPERSEDED:
        return {
            "outcome": decision.outcome,
            "winnerId": decision.document_id,
            "at": decision.decided_at.isoformat(),
        }
    if decision.outcome == DecisionOutcome.COMMITTED and decision.decided_at is not None:
        return {
            "outcome": decision.outcome,
            "id": decision.document_id,
            "hash": decision.digest,
            "at": decision.decided_at.isoformat(),
        }
    if decision.outcome == DecisionOutcome.ABANDONED:
        return {"outcome": decision.outcome, "at": decision.decided_at.isoformat()}
    raise ValueError("Unsupported admission decision")
