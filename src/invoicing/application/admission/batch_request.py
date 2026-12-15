from __future__ import annotations

from dataclasses import dataclass

from invoicing.application.admission.admission_records import batch_reference_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.batch_envelope import BatchEnvelope
from invoicing.application.admission.batch_manifest import BatchManifest
from invoicing.application.admission.batch_rows import BatchRows
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.admission_key import AdmissionKey
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey

BATCH_OPERATION = "BATCH"


@dataclass(frozen=True, slots=True)
class BatchRequest:
    scope: AdmissionScope
    admission_key: str
    external_id: str
    family: DocumentFamily
    digest: str
    payload: dict[str, JsonValue]
    row_count: int
    operation = BATCH_OPERATION

    @property
    def business_reference(self) -> str:
        return self.external_id

    @property
    def reservation_key(self) -> StateKey:
        return batch_reference_key(self.scope.target, self.external_id)

    @classmethod
    def from_payload(
        cls,
        scope: AdmissionScope,
        idempotency_key: str,
        payload: dict[str, PayloadValue],
        profile: StateItem | None,
    ) -> BatchRequest:
        envelope = BatchEnvelope.read(payload, scope, profile)
        if envelope.rows is None:
            raise ValueError("Expected inline rows")
        return cls._build(scope, idempotency_key, envelope, None)

    @classmethod
    def from_manifest(
        cls,
        scope: AdmissionScope,
        idempotency_key: str,
        envelope: BatchEnvelope,
        manifest: BatchManifest,
    ) -> BatchRequest:
        if not envelope.upload_id or not envelope.version_id or envelope.rows is not None:
            raise ValueError("Expected a versioned upload")
        return cls._build(scope, idempotency_key, envelope, manifest)

    @staticmethod
    def _build(
        scope: AdmissionScope,
        transport: str,
        envelope: BatchEnvelope,
        manifest: BatchManifest | None,
    ) -> BatchRequest:
        key = AdmissionKey(
            scope.environment, scope.issuer_id, scope.client_id, BATCH_OPERATION, transport
        )
        encoded = key.encode()
        rows = BatchRows(scope, envelope.family)
        source = manifest.rows if manifest else envelope.rows or []
        digest = rows.digest(source, BATCH_OPERATION, inline=manifest is None)
        payload: dict[str, JsonValue] = {
            "batchExternalId": envelope.external_id,
            "documentType": envelope.family.value,
        }
        if manifest:
            payload["manifest"] = manifest.reference
        else:
            payload["rows"] = rows.inline
        return BatchRequest(
            scope, encoded, envelope.external_id, envelope.family, digest, payload, rows.count
        )
