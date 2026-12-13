from dataclasses import replace
from enum import StrEnum

from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_value import StateValue

CANCELLATION_STATE = "cancellationState"
CANCELLATION_RESERVATION = "cancellationReservation"
CANCELLATION_REFERENCE = "cancellationRef"
MODIFIED_DOCUMENT_CANCELLATION_PENDING = "MODIFIED_DOCUMENT_CANCELLATION_PENDING"


class CancellationState(StrEnum):
    REQUESTED = "REQUESTED"
    CONFIRMED = "CONFIRMED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


def blocks_credit(fields: dict[str, StateValue]) -> bool:
    return CANCELLATION_RESERVATION in fields or fields.get(CANCELLATION_STATE) not in (
        None,
        CancellationState.REJECTED,
        CancellationState.EXPIRED,
    )


def guard_credit_reservation(patch: StatePatch) -> StatePatch:
    conditions = tuple(
        replace(
            predicate,
            equal={**predicate.equal, **({CANCELLATION_STATE: state} if state is not None else {})},
            absent=predicate.absent
            | (
                {CANCELLATION_RESERVATION, CANCELLATION_STATE}
                if state is None
                else {CANCELLATION_RESERVATION}
            ),
        )
        for predicate in patch.any_condition
        for state in (None, CancellationState.REJECTED, CancellationState.EXPIRED)
    )
    return replace(patch, any_condition=conditions)
