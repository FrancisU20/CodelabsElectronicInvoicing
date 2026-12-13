from __future__ import annotations

from enum import StrEnum

from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver


class GapResolutionState(StrEnum):
    PREPARING = "PREPARING"
    RECORDED = "RECORDED"

    @staticmethod
    def apply(
        event: Transition[GapResolutionState], observer: TransitionObserver
    ) -> GapResolutionState:
        return event.resolve(
            {GapResolutionState.PREPARING: frozenset({GapResolutionState.RECORDED})}, {}, observer
        )
