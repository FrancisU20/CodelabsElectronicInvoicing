from dataclasses import dataclass

from invoicing.application.admission.admission_error import (
    MODIFIED_DOCUMENT_VALUE_EXCEEDED,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch

RESERVED_CREDIT_CENTS = "reservedCreditCents"
CREDIT_NOTE_CENTS = "creditNoteCents"
RESERVED_DEBIT_CENTS = "reservedDebitCents"
DEBIT_NOTE_CENTS = "debitNoteCents"
NOTE_FIELDS = {RESERVED_DEBIT_CENTS: DEBIT_NOTE_CENTS, RESERVED_CREDIT_CENTS: CREDIT_NOTE_CENTS}


@dataclass(frozen=True, slots=True)
class NoteReservation:
    source: StateItem
    ceilings: dict[str, int]
    amounts: dict[str, int]

    counter: str = RESERVED_CREDIT_CENTS

    def require_capacity(self) -> None:
        if any(
            _balance(self.source, field) + self.amounts[field] > ceiling
            for field, ceiling in self.ceilings.items()
        ):
            raise AdmissionError(MODIFIED_DOCUMENT_VALUE_EXCEEDED)

    def reserve(self, target: AdmissionTarget) -> StatePatch:
        return adjust_note_reservation(
            self.source.key,
            target,
            self.amounts,
            limits={
                field: ceiling - self.amounts[field] + 1 for field, ceiling in self.ceilings.items()
            },
        )


def _balance(source: StateItem, field: str) -> int:
    reserved = source.attributes.get(field)
    if type(reserved) is not int or reserved < 0:
        raise AdmissionError(UNAVAILABLE)
    return reserved


def adjust_note_reservation(
    key: StateKey,
    target: AdmissionTarget,
    amounts: dict[str, int],
    *,
    limits: dict[str, int] | None = None,
) -> StatePatch:
    return StatePatch(
        key,
        StateChanges(increment=amounts),
        (
            StateCondition(
                equal={
                    "issuerId": target.issuer_id,
                    "fiscalEnvironment": target.environment,
                    "fiscalStatus": FiscalStatus.AUTHORIZED,
                },
                less_than=limits or {},
            ),
        ),
    )
