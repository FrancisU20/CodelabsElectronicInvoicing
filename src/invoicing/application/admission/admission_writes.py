from datetime import datetime

from invoicing.application.admission.admission_anchor import AdmissionAnchor
from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_records import (
    INITIAL_REVISION,
    admission_state_key,
    document_header_key,
)
from invoicing.application.admission.batch_request import BatchRequest
from invoicing.application.admission.correction_reservation import (
    correction_fields,
)
from invoicing.application.admission.credit_invoice_snapshot import credit_invoice_snapshot
from invoicing.application.admission.credit_note_limit import (
    NOTE_FIELDS,
    NoteReservation,
)
from invoicing.application.admission.credit_tax_bases import (
    NOTE_VAT_BASE,
    RESERVED_VAT_BASE,
)
from invoicing.application.admission.invoice_request import (
    MODIFIED_DATE,
    MODIFIED_DOCUMENT_ID,
    MODIFIED_NUMBER,
    InvoiceRequest,
)
from invoicing.application.document_effects import (
    ABSENT,
)
from invoicing.application.due_index import (
    DUE_PARTITION,
    DUE_TIME,
    due_shard,
    epoch_ms,
)
from invoicing.application.import_row import ImportRow
from invoicing.application.series.numbering_mode import MODE, NumberingMode
from invoicing.domain.states.admission_record_state import AdmissionRecordState
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_value import StateScalar, StateValue


def create(key: StateKey, attributes: dict[str, StateValue]) -> StatePut:
    return StatePut(StateItem(key, attributes), (ABSENT,))


def change(
    key: StateKey,
    attributes: dict[str, StateValue],
    previous: dict[str, StateScalar],
    *,
    remove: frozenset[str] = frozenset(),
) -> StatePatch:
    return StatePatch(
        key, StateChanges(assign=attributes, remove=remove), (StateCondition(equal=previous),)
    )


def pending_admission(
    request: InvoiceRequest | BatchRequest, anchor: AdmissionAnchor, due_at: datetime
) -> StatePut:
    key = request.admission_key
    return create(
        admission_state_key(key),
        {
            "state": AdmissionRecordState.PENDING,
            "resourceId": anchor.document_id,
            "operation": request.operation,
            **correction_fields(
                request.correction if isinstance(request, InvoiceRequest) else None
            ),
            "issuerId": request.scope.issuer_id,
            "fiscalEnvironment": request.scope.environment,
            DUE_PARTITION: due_shard(request.scope.environment, key),
            DUE_TIME: epoch_ms(due_at),
        },
    )


def header_fields(
    request: InvoiceRequest | BatchRequest, anchor: AdmissionAnchor
) -> dict[str, StateValue]:
    return {
        "fiscalStatus": FiscalStatus.ADMISSION_PENDING,
        "fiscalEnvironment": request.scope.environment,
        "issuerId": request.scope.issuer_id,
        "admissionKey": request.admission_key,
        "activationGeneration": anchor.activation_generation,
        **anchor.custody.fields(),
        **({"clientId": anchor.client_id} if anchor.client_id is not None else {}),
        "revision": INITIAL_REVISION,
    }


def pending_header(
    request: InvoiceRequest, anchor: AdmissionAnchor, limit: NoteReservation | None
) -> StatePut:
    return create(
        document_header_key(anchor.document_id),
        {
            **credit_invoice_snapshot(request.payload),
            **(_credit_reference(request, limit) if limit is not None else {}),
            **header_fields(request, anchor),
            "externalId": request.external_id,
            "seriesKey": request.number.series.partition,
            **(
                {MODE: NumberingMode.AUTOMATIC}
                if request.number.sequential is None
                else {"sequential": request.number.sequential}
            ),
            "issueDate": request.number.issue_date.isoformat(),
        },
    )


def _credit_reference(request: InvoiceRequest, limit: NoteReservation) -> dict[str, StateValue]:
    identifier = request.payload.get(MODIFIED_DOCUMENT_ID)
    if not isinstance(identifier, str):
        raise AdmissionError(UNAVAILABLE)
    return {
        MODIFIED_DOCUMENT_ID: identifier,
        NOTE_FIELDS[limit.counter]: limit.amounts[limit.counter],
        **{
            f"{NOTE_VAT_BASE}{field.removeprefix(RESERVED_VAT_BASE)}": cents
            for field, cents in limit.amounts.items()
            if field.startswith(RESERVED_VAT_BASE)
        },
    }


def batch_fields(
    request: InvoiceRequest, row: ImportRow, limit: NoteReservation | None
) -> dict[str, StateValue]:
    scope = request.scope
    anchor = AdmissionAnchor(
        row.document_id,
        request.digest,
        scope.activation_generation,
        scope.client_id,
        request.external_id,
        custody=scope.custody,
    )
    fields = pending_header(request, anchor, limit).state_item.attributes
    fields.update(
        batchId=row.checkpoint.batch_id,
        batchPosition=row.position,
        fiscalStatus=FiscalStatus.ACCEPTED,
    )
    fields.update(
        {
            name: str(request.payload[name])
            for name in (MODIFIED_NUMBER, MODIFIED_DATE)
            if name in request.payload
        }
    )
    if row.span is not None:
        fields.update(manifestStart=row.span.start, manifestBytes=len(row.span))
    return fields
