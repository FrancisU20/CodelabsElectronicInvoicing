from __future__ import annotations

from enum import StrEnum

from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver


class AttemptPhase(StrEnum):
    WAITING_SLOT = "WAITING_SLOT"
    SENDING = "SENDING"

    @staticmethod
    def apply(event: Transition[AttemptPhase], observer: TransitionObserver) -> AttemptPhase:
        return event.resolve(
            {AttemptPhase.WAITING_SLOT: frozenset({AttemptPhase.SENDING})}, {}, observer
        )
