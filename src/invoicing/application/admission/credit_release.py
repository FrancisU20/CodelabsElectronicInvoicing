from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.credit_note_limit import (
    NOTE_FIELDS,
    adjust_note_reservation,
)
from invoicing.application.admission.credit_tax_bases import NOTE_VAT_BASE, RESERVED_VAT_BASE
from invoicing.application.admission.invoice_request import MODIFIED_DOCUMENT_ID
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_patch import StatePatch


def release_credit(header: StateItem | None, target: AdmissionTarget) -> tuple[StatePatch, ...]:
    if header is None:
        return ()
    identifier = header.attributes.get(MODIFIED_DOCUMENT_ID)
    counter = next(
        (name for name, field in NOTE_FIELDS.items() if field in header.attributes), None
    )
    if counter is None:
        return ()
    field_name = NOTE_FIELDS[counter]
    cents = header.attributes.get(field_name)
    if not isinstance(identifier, str) or type(cents) is not int or cents < 0:
        return ()
    bases = {
        f"{RESERVED_VAT_BASE}{field.removeprefix(NOTE_VAT_BASE)}": -base
        for field, base in header.attributes.items()
        if field.startswith(NOTE_VAT_BASE) and type(base) is int and base >= 0
    }
    return (
        adjust_note_reservation(
            document_header_key(identifier), target, {counter: -cents, **bases}
        ),
    )
