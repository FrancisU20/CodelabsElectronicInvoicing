from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType

from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver


class SeriesTurnState(StrEnum):
    IDLE = "IDLE"
    GAP_OPEN = "GAP_OPEN"
    HELD = "HELD"

    @staticmethod
    def apply(event: Transition[SeriesTurnState], observer: TransitionObserver) -> SeriesTurnState:
        return event.resolve(ORDINARY, CONDITIONAL, observer)


ORDINARY = MappingProxyType(
    {
        SeriesTurnState.IDLE: frozenset({SeriesTurnState.GAP_OPEN, SeriesTurnState.HELD}),
        SeriesTurnState.GAP_OPEN: frozenset({SeriesTurnState.HELD}),
        SeriesTurnState.HELD: frozenset({SeriesTurnState.IDLE, SeriesTurnState.GAP_OPEN}),
    }
)
CONDITIONAL = MappingProxyType(
    {(SeriesTurnState.GAP_OPEN, SeriesTurnState.IDLE): frozenset({TransitionCause.SKIP_GAP})}
)
