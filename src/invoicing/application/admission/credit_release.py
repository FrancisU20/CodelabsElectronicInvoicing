from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.credit_note_limit import (
    CREDIT_NOTE_CENTS,
    RESERVED_CREDIT_CENTS,
)
from invoicing.application.admission.credit_tax_bases import NOTE_VAT_BASE, RESERVED_VAT_BASE
from invoicing.application.admission.invoice_request import MODIFIED_DOCUMENT_ID
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_patch import StatePatch


def release_credit(header: StateItem | None, target: AdmissionTarget) -> tuple[StatePatch, ...]:
    if header is None:
        return ()
    identifier = header.attributes.get(MODIFIED_DOCUMENT_ID)
    cents = header.attributes.get(CREDIT_NOTE_CENTS)
    if not isinstance(identifier, str) or type(cents) is not int or cents < 0:
        return ()
    bases = {
        f"{RESERVED_VAT_BASE}{field.removeprefix(NOTE_VAT_BASE)}": -base
        for field, base in header.attributes.items()
        if field.startswith(NOTE_VAT_BASE) and type(base) is int and base >= 0
    }
    return (
        StatePatch(
            document_header_key(identifier),
            StateChanges(increment={RESERVED_CREDIT_CENTS: -cents, **bases}),
            (
                StateCondition(
                    equal={
                        "issuerId": target.issuer_id,
                        "fiscalEnvironment": target.environment,
                        "fiscalStatus": FiscalStatus.AUTHORIZED,
                    }
                ),
            ),
        ),
    )
