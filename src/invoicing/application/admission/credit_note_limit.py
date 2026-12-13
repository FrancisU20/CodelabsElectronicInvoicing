from dataclasses import dataclass

from invoicing.application.admission.admission_error import (
    MODIFIED_DOCUMENT_VALUE_EXCEEDED,
    UNAVAILABLE,
    AdmissionError,
)
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.credit_tax_bases import NOTE_VAT_BASE, RESERVED_VAT_BASE
from invoicing.application.admission.invoice_request import MODIFIED_DOCUMENT_ID
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch

RESERVED_CREDIT_CENTS = "reservedCreditCents"
CREDIT_NOTE_CENTS = "creditNoteCents"


@dataclass(frozen=True, slots=True)
class CreditNoteLimit:
    source: StateItem
    ceilings: dict[str, int]
    amounts: dict[str, int]

    def require_capacity(self) -> None:
        if any(
            _balance(self.source, field) + cents > self.ceilings[field]
            for field, cents in self.amounts.items()
        ):
            raise AdmissionError(MODIFIED_DOCUMENT_VALUE_EXCEEDED)

    def reserve(self, target: AdmissionTarget) -> StatePatch:
        return _adjust_credit(
            self.source.key,
            target,
            self.amounts,
            limits={
                field: self.ceilings[field] - cents + 1 for field, cents in self.amounts.items()
            },
        )


def _balance(source: StateItem, field: str) -> int:
    reserved = source.attributes.get(field)
    if type(reserved) is not int or reserved < 0:
        raise AdmissionError(UNAVAILABLE)
    return reserved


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
        _adjust_credit(
            document_header_key(identifier),
            target,
            {RESERVED_CREDIT_CENTS: -cents, **bases},
        ),
    )


def _adjust_credit(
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
