from collections import deque
from collections.abc import Iterable
from hashlib import sha256

from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.batch_envelope import MANIFEST_MAX_ROWS
from invoicing.application.admission.invoice_request import (
    canonicalize_document,
    validate_document_shape,
)
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import (
    JsonValue,
    PayloadValue,
    canonical_json_bytes,
    normalize_payload,
)
from invoicing.domain.hashing.payload_hash import PAYLOAD_HASH_PREFIX, payload_envelope


class BatchRows:
    def __init__(self, scope: AdmissionScope, family: DocumentFamily) -> None:
        self._scope = scope
        self._family = family
        self._external_ids: set[str] = set()
        self.inline: list[JsonValue] = []

    @property
    def count(self) -> int:
        return len(self._external_ids)

    def digest(self, source: Iterable[PayloadValue], operation: str, *, inline: bool) -> str:
        envelope = payload_envelope(
            operation,
            self._scope.environment,
            self._scope.issuer_id,
            {"documentType": self._family.value, "rows": []},
        )
        prefix, marker, suffix = envelope.partition(b'"rows":[]')
        if not marker:
            raise ValueError("Invalid canonical batch envelope")
        digest = sha256(prefix + marker[:-1])

        def append(entry: PayloadValue) -> None:
            if self.count:
                digest.update(b",")
            digest.update(self._row(entry, inline=inline))

        deque(map(append, source), maxlen=0)
        if not self.count:
            raise ValueError("Empty batch")
        digest.update(b"]" + suffix)
        return f"{PAYLOAD_HASH_PREFIX}{digest.hexdigest()}"

    def _row(self, entry: PayloadValue, *, inline: bool) -> bytes:
        if self.count >= MANIFEST_MAX_ROWS:
            raise ValueError("Too many batch rows")
        normalized, external = normalize_batch_row(entry, self._family)
        if external in self._external_ids:
            raise ValueError("Repeated external ID")
        number = InvoiceNumber.read(self._scope, normalized, self._family)
        self._external_ids.add(external)
        if inline:
            self.inline.append(normalized.copy())
        normalized["fechaEmision"] = number.issue_date.isoformat()
        return canonical_json_bytes(normalized)


def normalize_batch_row(
    entry: PayloadValue, family: DocumentFamily
) -> tuple[dict[str, JsonValue], str]:
    if not isinstance(entry, dict) or entry.get("documentType") != family:
        raise ValueError("Invalid batch row family")
    canonical = canonicalize_document(entry, family, defer_policy=True)
    return validate_document_shape(normalize_payload(canonical), family, defer_policy=True)
