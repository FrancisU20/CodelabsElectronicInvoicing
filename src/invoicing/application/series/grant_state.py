from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType

from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver


class GrantState(StrEnum):
    PENDING = "PENDING"
    HELD = "HELD"
    DONE = "DONE"

    @staticmethod
    def apply(transition: Transition[GrantState], observer: TransitionObserver) -> GrantState:
        return transition.resolve(GRANT_TRANSITIONS, NO_CONDITIONS, observer)


GRANT_TRANSITIONS = MappingProxyType(
    {
        GrantState.PENDING: frozenset({GrantState.HELD}),
        GrantState.HELD: frozenset({GrantState.DONE}),
    }
)
NO_CONDITIONS: MappingProxyType[tuple[GrantState, GrantState], frozenset[TransitionCause]] = (
    MappingProxyType({})
)
