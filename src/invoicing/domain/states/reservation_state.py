from __future__ import annotations

from enum import StrEnum

from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver


class ReservationState(StrEnum):
    RESERVED = "RESERVED"
    ACTIVE = "ACTIVE"

    @staticmethod
    def apply(
        event: Transition[ReservationState], observer: TransitionObserver
    ) -> ReservationState:
        return event.resolve(
            {ReservationState.RESERVED: frozenset({ReservationState.ACTIVE})}, {}, observer
        )
