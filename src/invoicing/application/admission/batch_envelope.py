from __future__ import annotations

from dataclasses import dataclass

from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.family_gate import FAMILY_GATES, require_family_enabled
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import PayloadValue, normalize_payload
from invoicing.ports.state.state_item import StateItem

INLINE_MAX_BYTES = 5 * 1024 * 1024
INLINE_MAX_ROWS = 500
MANIFEST_MAX_LINE_BYTES = 1024 * 1024
MANIFEST_MAX_ROWS = 10_000
MANIFEST_MAX_BYTES = 256 * 1024 * 1024
COMMON_FIELDS = {"batchExternalId", "documentType"}


@dataclass(frozen=True, slots=True)
class BatchEnvelope:
    family: DocumentFamily
    external_id: str
    rows: list[PayloadValue] | None = None
    upload_id: str | None = None
    version_id: str | None = None

    @classmethod
    def read(
        cls, payload: dict[str, PayloadValue], scope: AdmissionScope, profile: StateItem | None
    ) -> BatchEnvelope:
        kind = payload.get("documentType")
        if not isinstance(kind, str):
            raise ValueError("Missing batch family")
        family = DocumentFamily(kind)
        external = normalize_payload(payload.get("batchExternalId"))
        if not isinstance(external, str) or not external:
            raise ValueError("Missing batch external ID")
        if family in FAMILY_GATES:
            require_family_enabled(profile, family, scope.environment)
        match payload:
            case {"rows": list(rows)} if payload.keys() == COMMON_FIELDS | {"rows"}:
                if not 1 <= len(rows) <= INLINE_MAX_ROWS:
                    raise ValueError("Invalid inline row count")
                return cls(family, external, rows=rows)
            case {"uploadId": str(upload), "versionId": str(version)} if (
                payload.keys() == COMMON_FIELDS | {"uploadId", "versionId"}
                and upload
                and version
                and version != "null"
                and version.isprintable()
                and version.strip() == version
            ):
                return cls(family, external, upload_id=upload, version_id=version)
        raise ValueError("Expected inline rows or a versioned upload")
