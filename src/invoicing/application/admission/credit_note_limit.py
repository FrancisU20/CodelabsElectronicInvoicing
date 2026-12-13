from dataclasses import dataclass

from invoicing.application.admission.admission_error import (
    MODIFIED_DOCUMENT_VALUE_EXCEEDED,
    AdmissionError,
)
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch

RESERVED_CREDIT_CENTS = "reservedCreditCents"
CREDIT_NOTE_CENTS = "creditNoteCents"
CENTS_PER_UNIT = 100


@dataclass(frozen=True, slots=True)
class CreditNoteLimit:
    source: StateKey
    invoice_cents: int
    note_cents: int
    reserved_cents: int

    def require_capacity(self) -> None:
        if self.reserved_cents + self.note_cents > self.invoice_cents:
            raise AdmissionError(MODIFIED_DOCUMENT_VALUE_EXCEEDED)

    def reserve(self, target: AdmissionTarget) -> StatePatch:
        return StatePatch(
            self.source,
            StateChanges(increment={RESERVED_CREDIT_CENTS: self.note_cents}),
            (
                StateCondition(
                    equal={
                        "issuerId": target.issuer_id,
                        "fiscalEnvironment": target.environment,
                        "fiscalStatus": FiscalStatus.AUTHORIZED,
                    },
                    less_than={
                        RESERVED_CREDIT_CENTS: self.invoice_cents - self.note_cents + 1,
                    },
                ),
            ),
        )
