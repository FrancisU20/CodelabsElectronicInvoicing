import json
from datetime import datetime

from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_decision import AdmissionDecision
from invoicing.application.admission.admission_error import (
    IN_PROGRESS,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.invoice_request import INVOICE_OPERATION, InvoiceRequest
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed

ANCHOR_TAG = "confirmed"


class AdmissionJournal:
    def __init__(self, objects: ObjectStore) -> None:
        self._objects = objects

    def anchor(self, scope: AdmissionScope, key: str) -> AdmissionAnchor | None:
        stored = self._objects.get(f"{_prefix(scope, key)}/anchor.json")
        if stored is None:
            return None
        match _record(stored.content):
            case {
                "id": str(identifier),
                "hash": str(digest),
                "activationGeneration": int(generation),
            } if type(generation) is int:
                return AdmissionAnchor(identifier, digest, generation)
            case _:
                raise AdmissionError(UNAVAILABLE)

    def create_anchor(self, request: InvoiceRequest, identifier: str) -> AdmissionAnchor:
        generation = request.scope.activation_generation
        record: JsonValue = {
            "id": identifier,
            "operation": INVOICE_OPERATION,
            "businessKey": request.external_id,
            "hash": request.digest,
            "payload": request.payload,
            "fiscalEnvironment": request.scope.environment,
            "issuerId": request.scope.issuer_id,
            "activationGeneration": generation,
        }
        key = f"{_prefix(request.scope, request.admission_key)}/anchor.json"
        try:
            self._objects.put_if_absent(
                key, canonical_json_bytes(record), tags={ANCHOR_TAG: "false"}
            )
        except PreconditionFailed:
            existing = self.anchor(request.scope, request.admission_key)
            if existing is None:
                raise AdmissionError(IN_PROGRESS) from None
            return existing
        return AdmissionAnchor(identifier, request.digest, generation)

    def decision(self, scope: AdmissionScope, key: str) -> AdmissionDecision | None:
        stored = self._objects.get(f"{_prefix(scope, key)}/decision.json")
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
            case {"outcome": DecisionOutcome.SUPERSEDED, "winnerId": str(identifier)}:
                return AdmissionDecision(DecisionOutcome.SUPERSEDED, identifier)
            case {"outcome": DecisionOutcome.ABANDONED}:
                return AdmissionDecision(DecisionOutcome.ABANDONED)
            case _:
                raise AdmissionError(UNAVAILABLE)

    def record(
        self, scope: AdmissionScope, admission_key: str, decision: AdmissionDecision
    ) -> AdmissionDecision:
        key = f"{_prefix(scope, admission_key)}/decision.json"
        try:
            self._objects.put_if_absent(key, canonical_json_bytes(_decision_record(decision)))
        except PreconditionFailed:
            existing = self.decision(scope, admission_key)
            if existing is None:
                raise AdmissionError(IN_PROGRESS) from None
            return existing
        return decision

    def mark_confirmed(self, scope: AdmissionScope, admission_key: str) -> None:
        stored = self._objects.get(f"{_prefix(scope, admission_key)}/anchor.json")
        if stored is not None and stored.tags.get(ANCHOR_TAG) != "true":
            self._objects.set_tags(stored.reference, {**stored.tags, ANCHOR_TAG: "true"})


def _prefix(scope: AdmissionScope, admission_key: str) -> str:
    return f"admissions/{scope.environment}/{scope.issuer_id}/{admission_key}"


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
    if decision.outcome == DecisionOutcome.SUPERSEDED:
        return {"outcome": decision.outcome, "winnerId": decision.document_id}
    if decision.outcome == DecisionOutcome.COMMITTED and decision.decided_at is not None:
        return {
            "outcome": decision.outcome,
            "id": decision.document_id,
            "hash": decision.digest,
            "at": decision.decided_at.isoformat(),
        }
    raise ValueError("Unsupported admission decision")
