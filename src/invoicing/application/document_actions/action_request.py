import re
from dataclasses import dataclass
from typing import Self

from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.document_actions.action_kind import ActionKind
from invoicing.application.document_actions.cancellation_state import CancellationState
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.domain.hashing.payload_hash import payload_hash
from invoicing.ports.state.state_key import StateKey

REFERENCE = re.compile(r"[A-Za-z0-9._-]{1,128}")


@dataclass(frozen=True, slots=True)
class ActionRequest:
    scope: AdmissionScope
    document_id: str
    kind: ActionKind
    external_id: str
    admission_key: str
    digest: str
    payload: dict[str, JsonValue]

    @property
    def operation(self) -> str:
        return self.kind.value

    @property
    def business_reference(self) -> str:
        return self.external_id

    @property
    def reservation(self) -> StateKey:
        return StateKey(f"DOC#{self.document_id}", f"{self.kind.key_prefix}#{self.external_id}")

    @classmethod
    def read(
        cls,
        scope: AdmissionScope,
        document_id: str,
        kind: ActionKind,
        transport_key: str,
        payload: dict[str, JsonValue],
    ) -> Self:
        reference = payload.get(kind.reference_field)
        if not isinstance(reference, str) or REFERENCE.fullmatch(reference) is None:
            raise ValueError("Invalid document operation reference")
        if kind is ActionKind.CANCELLATION_RESULT:
            _validate_result(payload)
        elif set(payload) != {kind.reference_field}:
            raise ValueError("Unexpected document operation fields")
        fields: dict[str, PayloadValue] = {
            field: value for field, value in payload.items() if isinstance(value, str)
        }
        digest = payload_hash(kind, scope.environment, scope.issuer_id, [document_id, fields])
        admission = AdmissionKey(
            scope.environment, scope.issuer_id, scope.client_id, kind, transport_key
        )
        return cls(scope, document_id, kind, reference, admission.encode(), digest, payload)


def _validate_result(payload: dict[str, JsonValue]) -> None:
    evidence = payload.get("evidenceRef")
    outcome = payload.get("outcome")
    if (
        set(payload) != {"cancellationRef", "outcome", "evidenceRef"}
        or not isinstance(outcome, str)
        or outcome not in CancellationState
        or outcome == CancellationState.REQUESTED
        or not isinstance(evidence, str)
        or REFERENCE.fullmatch(evidence) is None
    ):
        raise ValueError("Invalid cancellation outcome")
