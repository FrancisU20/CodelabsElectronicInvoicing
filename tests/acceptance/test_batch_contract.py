import json
from dataclasses import replace

import pytest

from invoicing.application.admission.admission_error import AdmissionError
from invoicing.application.admission.batch_envelope import BatchEnvelope
from invoicing.application.admission.batch_manifest import BatchManifest
from invoicing.application.admission.batch_request import BATCH_OPERATION, BatchRequest
from invoicing.application.admission.family_gate import FAMILY_GATES
from invoicing.application.admission.invoice_request import InvoiceRequest
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import PayloadValue
from invoicing.domain.hashing.payload_hash import payload_hash
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from tests.acceptance.test_batch_activation import _post
from tests.acceptance.test_batch_reservation import BatchRig
from tests.acceptance.test_invoice_admission import BODY, SCOPE
from tests.acceptance.test_purchase_settlement import SETTLEMENT

pytestmark = pytest.mark.arch("§4.1 §6.2")
FIRST: dict[str, PayloadValue] = json.loads(BODY)
SECOND: dict[str, PayloadValue] = {**FIRST, "externalId": "second", "ptoEmi": "002"}
INLINE: dict[str, PayloadValue] = {
    "batchExternalId": "synthetic",
    "documentType": "01",
    "rows": [FIRST, SECOND],
}
UPLOAD: dict[str, PayloadValue] = {
    "batchExternalId": "synthetic",
    "documentType": "01",
    "uploadId": "opaque",
    "versionId": "uploaded",
}


def test_batch_hash_is_ordered_and_independent_of_source() -> None:
    inline = BatchRequest.from_payload(SCOPE, "first", INLINE, None)
    envelope = BatchEnvelope.read(UPLOAD, SCOPE, None)
    reference = {"key": "manifests/synthetic", "versionId": "copied"}
    manifest = BatchManifest(iter([{**FIRST, "total": "12.5"}, SECOND]), dict(reference))
    uploaded = BatchRequest.from_manifest(SCOPE, "second", envelope, manifest)
    reversed_batch = BatchRequest.from_payload(
        SCOPE, "third", {**INLINE, "rows": [SECOND, FIRST]}, None
    )
    canonical: list[PayloadValue] = [
        json.loads(json.dumps(InvoiceRequest.from_payload(SCOPE, "row", row).payload))
        for row in (FIRST, SECOND)
    ]
    expected = payload_hash(
        BATCH_OPERATION,
        SCOPE.environment,
        SCOPE.issuer_id,
        {"documentType": "01", "rows": canonical},
    )
    assert inline.digest == uploaded.digest == expected != reversed_batch.digest
    assert inline.row_count == uploaded.row_count == 2
    assert inline.admission_key != uploaded.admission_key
    assert uploaded.payload == {
        "batchExternalId": "synthetic",
        "documentType": "01",
        "manifest": reference,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"batchExternalId": ""},
        {"documentType": "99"},
        {"documentType": None},
        {"rows": []},
        {"rows": [{**FIRST, "documentType": "03"}]},
        {"rows": [FIRST, {**SECOND, "externalId": FIRST["externalId"]}]},
        {"rows": [{**FIRST, "total": "12.555"}]},
        {"rows": [{**FIRST, "externalId": str(position)} for position in range(501)]},
        {"rows": [FIRST], "uploadId": "opaque", "versionId": "uploaded"},
    ],
)
def test_batch_rejects_invalid_envelope_or_rows(changes: dict[str, PayloadValue]) -> None:
    with pytest.raises(ValueError):
        BatchRequest.from_payload(SCOPE, "transport", {**INLINE, **changes}, None)


@pytest.mark.parametrize("family", tuple(FAMILY_GATES))
def test_batch_enforces_family_gate_before_reading_rows(family: DocumentFamily) -> None:
    with pytest.raises(AdmissionError) as rejected:
        BatchEnvelope.read({**UPLOAD, "documentType": family.value}, SCOPE, None)
    assert rejected.value.code == FAMILY_GATES[family][1]


def test_batch_keeps_the_production_block_and_defers_supplier_policy() -> None:
    family = DocumentFamily.PURCHASE_SETTLEMENT
    profile = StateItem(StateKey("profile", "synthetic"), {FAMILY_GATES[family][0]: True})
    supplier: dict[str, PayloadValue] = json.loads(json.dumps(SETTLEMENT))
    supplier["tipoIdentificacionProveedor"] = "04"
    batch: dict[str, PayloadValue] = {**INLINE, "documentType": family.value, "rows": [supplier]}
    assert BatchRequest.from_payload(SCOPE, "transport", batch, profile).row_count == 1
    with pytest.raises(AdmissionError, match="PURCHASE_SETTLEMENT_PRODUCTION_BLOCKED"):
        BatchRequest.from_payload(
            replace(SCOPE, environment=FiscalEnvironment.PRODUCTION), "transport", batch, profile
        )


def test_batch_scope_isolates_transport_business_key_and_hash() -> None:
    original = BatchRequest.from_payload(SCOPE, "transport", INLINE, None)
    scoped = BatchRequest.from_payload(replace(SCOPE, issuer_id="other"), "transport", INLINE, None)
    assert original.admission_key != scoped.admission_key
    assert original.digest != scoped.digest
    assert original.reservation_key != scoped.reservation_key


@pytest.mark.parametrize("count", [0, 10001])
def test_batch_rejects_manifest_outside_row_limits(count: int) -> None:
    envelope = BatchEnvelope.read(UPLOAD, SCOPE, None)
    rows = ({**FIRST, "externalId": str(position)} for position in range(count))
    with pytest.raises(ValueError, match="Empty batch|Too many batch rows"):
        BatchRequest.from_manifest(
            SCOPE,
            "transport",
            envelope,
            BatchManifest(rows, {"key": "synthetic", "versionId": "stored"}),
        )


@pytest.mark.parametrize("missing", ["motivo", "modifiedDocumentId"])
def test_batch_requires_the_credit_note_reference_and_reason(missing: str) -> None:
    family = DocumentFamily.CREDIT_NOTE
    profile = StateItem(StateKey("profile", "synthetic"), {FAMILY_GATES[family][0]: True})
    note: dict[str, PayloadValue] = {
        **FIRST,
        "documentType": family.value,
        "motivo": "RETURN",
        "modifiedDocumentId": "0" * 26,
    }
    del note["pagos"]
    del note[missing]
    with pytest.raises(ValueError, match="reason"):
        BatchRequest.from_payload(
            SCOPE, "transport", {**INLINE, "documentType": family.value, "rows": [note]}, profile
        )


@pytest.mark.parametrize("count,status", [(500, 202), (501, 400)])
def test_batch_inline_row_limit(count: int, status: int) -> None:
    rows = [{**FIRST, "externalId": str(position)} for position in range(count)]
    reply = _post(BatchRig().service(), body=json.dumps({**INLINE, "rows": rows}))
    assert reply.status_code == status
