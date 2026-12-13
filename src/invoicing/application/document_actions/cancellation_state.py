from enum import StrEnum

from invoicing.ports.state.state_value import StateValue

CANCELLATION_STATE = "cancellationState"
CANCELLATION_RESERVATION = "cancellationReservation"
CANCELLATION_REFERENCE = "cancellationRef"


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
