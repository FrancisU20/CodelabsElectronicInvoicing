from collections.abc import Iterator
from itertools import islice

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.batch_envelope import MANIFEST_MAX_LINE_BYTES
from invoicing.application.admission.batch_rows import normalize_batch_row
from invoicing.application.admission.invoice_request import MODIFIED_DATE, MODIFIED_NUMBER
from invoicing.application.admission.manifest_admission import (
    manifest_destination,
    manifest_entries,
    manifest_reference,
)
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.state.state_item import StateItem


def batch_entries(
    objects: ObjectStore,
    payload: dict[str, JsonValue],
    destination: str,
    span: range | None = None,
) -> Iterator[tuple[dict[str, JsonValue], range | None]]:
    if "manifest" in payload:
        reference = manifest_reference(payload)
        if reference.key != destination or "rows" in payload:
            raise ValueError("Invalid manifest location")
        code = payload.get("documentType")
        if not isinstance(code, str):
            raise ValueError("Missing document type")
        family = DocumentFamily(code)
        return (
            (normalize_batch_row(row, family)[0], section)
            for row, section in manifest_entries(objects, reference, span)
        )
    rows = payload.get("rows")
    if not isinstance(rows, list) or span is not None:
        raise ValueError("Invalid inline batch")
    return ((_object(row), None) for row in rows)


def _object(row: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(row, dict):
        raise ValueError("Invalid batch row")
    return row


def row_payload(
    objects: ObjectStore, payload: dict[str, JsonValue], target: AdmissionTarget, header: StateItem
) -> dict[str, JsonValue]:
    fields = header.attributes
    batch = fields["batchId"]
    position = fields["batchPosition"]
    if not isinstance(batch, str) or type(position) is not int or position < 1:
        raise ValueError("Invalid row location")
    span = _span(header) if "manifest" in payload else None
    entries = batch_entries(objects, payload, manifest_destination(target, batch), span)
    if span is None:
        row, _ = next(islice(entries, position - 1, None), (None, None))
    else:
        ((row, _),) = entries
    if row is None or row.get("externalId") != fields.get("externalId"):
        raise ValueError("Mismatched batch row")
    issue_date = fields.get("issueDate")
    if not isinstance(issue_date, str):
        raise ValueError("Missing fiscal date")
    return {
        **row,
        "fechaEmision": issue_date,
        **{
            field: value
            for field in (MODIFIED_DATE, MODIFIED_NUMBER)
            if isinstance(value := fields.get(field), str)
        },
    }


def _span(header: StateItem) -> range:
    start = header.attributes.get("manifestStart")
    size = header.attributes.get("manifestBytes")
    if (
        type(start) is not int
        or start < 0
        or type(size) is not int
        or not 0 < size <= MANIFEST_MAX_LINE_BYTES
    ):
        raise ValueError("Invalid manifest span")
    return range(start, start + size)
