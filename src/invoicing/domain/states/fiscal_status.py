from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType

from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver


class FiscalStatus(StrEnum):
    ADMISSION_PENDING = "ADMISSION_PENDING"
    ACCEPTED = "ACCEPTED"
    ABANDONED = "ABANDONED"
    ORDER_HOLD = "ORDER_HOLD"
    GAP_DECISION_REQUIRED = "GAP_DECISION_REQUIRED"
    NUMBER_CLAIMED = "NUMBER_CLAIMED"
    CONFLICT = "CONFLICT"
    SIGNED = "SIGNED"
    SUBMITTING = "SUBMITTING"
    SRI_RECEIVED = "SRI_RECEIVED"
    RETURNED = "RETURNED"
    RECONCILING = "RECONCILING"
    AUTH_PENDING = "AUTH_PENDING"
    AUTHORIZED = "AUTHORIZED"
    NOT_AUTHORIZED = "NOT_AUTHORIZED"

    @staticmethod
    def apply(event: Transition[FiscalStatus], observer: TransitionObserver) -> FiscalStatus:
        return event.resolve(ORDINARY_TRANSITIONS, CONDITIONAL_TRANSITIONS, observer)


ORDINARY_TRANSITIONS = MappingProxyType(
    {
        FiscalStatus.ACCEPTED: frozenset(
            {
                FiscalStatus.ORDER_HOLD,
                FiscalStatus.NUMBER_CLAIMED,
                FiscalStatus.CONFLICT,
            }
        ),
        FiscalStatus.ORDER_HOLD: frozenset(
            {
                FiscalStatus.NUMBER_CLAIMED,
                FiscalStatus.GAP_DECISION_REQUIRED,
                FiscalStatus.CONFLICT,
            }
        ),
        FiscalStatus.GAP_DECISION_REQUIRED: frozenset({FiscalStatus.CONFLICT}),
        FiscalStatus.NUMBER_CLAIMED: frozenset({FiscalStatus.SIGNED, FiscalStatus.CONFLICT}),
        FiscalStatus.SIGNED: frozenset({FiscalStatus.SUBMITTING}),
        FiscalStatus.SUBMITTING: frozenset(
            {
                FiscalStatus.SRI_RECEIVED,
                FiscalStatus.RETURNED,
                FiscalStatus.RECONCILING,
            }
        ),
        FiscalStatus.RECONCILING: frozenset(
            {
                FiscalStatus.SRI_RECEIVED,
                FiscalStatus.RETURNED,
                FiscalStatus.AUTH_PENDING,
                FiscalStatus.AUTHORIZED,
                FiscalStatus.NOT_AUTHORIZED,
            }
        ),
        FiscalStatus.SRI_RECEIVED: frozenset(
            {
                FiscalStatus.AUTH_PENDING,
                FiscalStatus.AUTHORIZED,
                FiscalStatus.NOT_AUTHORIZED,
                FiscalStatus.RECONCILING,
            }
        ),
        FiscalStatus.AUTH_PENDING: frozenset(
            {
                FiscalStatus.AUTHORIZED,
                FiscalStatus.NOT_AUTHORIZED,
                FiscalStatus.RECONCILING,
            }
        ),
    }
)

CONDITIONAL_TRANSITIONS = MappingProxyType(
    {
        (FiscalStatus.ADMISSION_PENDING, FiscalStatus.ACCEPTED): frozenset(
            {TransitionCause.ACTIVATION}
        ),
        (FiscalStatus.ADMISSION_PENDING, FiscalStatus.ABANDONED): frozenset(
            {
                TransitionCause.ADMISSION_DECIDED,
            }
        ),
        (FiscalStatus.GAP_DECISION_REQUIRED, FiscalStatus.ORDER_HOLD): frozenset(
            {
                TransitionCause.WAIT,
                TransitionCause.PREDECESSOR_TAKES_TURN,
            }
        ),
        (FiscalStatus.GAP_DECISION_REQUIRED, FiscalStatus.NUMBER_CLAIMED): frozenset(
            {
                TransitionCause.SKIP_WITH_TURN,
            }
        ),
        (FiscalStatus.SUBMITTING, FiscalStatus.SUBMITTING): frozenset(
            {
                TransitionCause.R1_WITH_NEW_ATTEMPT,
            }
        ),
        (FiscalStatus.RECONCILING, FiscalStatus.SUBMITTING): frozenset(
            {
                TransitionCause.R1_WITH_NEW_ATTEMPT,
                TransitionCause.R3,
            }
        ),
        (FiscalStatus.RETURNED, FiscalStatus.SIGNED): frozenset(
            {
                TransitionCause.CORRECTABLE_NEXT_REVISION,
            }
        ),
        (FiscalStatus.NOT_AUTHORIZED, FiscalStatus.SIGNED): frozenset(
            {
                TransitionCause.CORRECTABLE_NEXT_REVISION,
            }
        ),
    }
)
