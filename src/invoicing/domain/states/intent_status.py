from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType

from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver


class IntentStatus(StrEnum):
    PENDING = "PENDING"
    CLAIMED = "CLAIMED"
    PUBLISHED = "PUBLISHED"
    DONE = "DONE"

    @staticmethod
    def apply(event: Transition[IntentStatus], observer: TransitionObserver) -> IntentStatus:
        return event.resolve(ORDINARY_TRANSITIONS, CONDITIONAL_TRANSITIONS, observer)


ORDINARY_TRANSITIONS = MappingProxyType(
    {
        IntentStatus.PENDING: frozenset({IntentStatus.CLAIMED}),
        IntentStatus.CLAIMED: frozenset({IntentStatus.PUBLISHED}),
    }
)

CONDITIONAL_TRANSITIONS = MappingProxyType(
    {
        (IntentStatus.CLAIMED, IntentStatus.PENDING): frozenset({TransitionCause.CLAIM_EXPIRED}),
        (IntentStatus.PUBLISHED, IntentStatus.PUBLISHED): frozenset(
            {
                TransitionCause.REPUBLISH_WITH_INCREMENT,
            }
        ),
        (IntentStatus.PUBLISHED, IntentStatus.DONE): frozenset(
            {TransitionCause.EFFECT_TRANSACTION}
        ),
    }
)
