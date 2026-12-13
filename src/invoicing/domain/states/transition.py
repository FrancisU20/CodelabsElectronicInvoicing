from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from invoicing.domain.states.invalid_transition import InvalidTransition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver

INVALID_TRANSITION_METRIC = "InvalidTransitionRejected"


@dataclass(frozen=True, slots=True)
class Transition[Status: StrEnum]:
    current: Status
    target: Status
    cause: TransitionCause = TransitionCause.STANDARD

    def resolve(
        self,
        ordinary: Mapping[Status, frozenset[Status]],
        conditional: Mapping[tuple[Status, Status], frozenset[TransitionCause]],
        observer: TransitionObserver,
    ) -> Status:
        pair = (self.current, self.target)
        ordinary_allowed = self.target in ordinary.get(self.current, ())
        declared = ordinary_allowed or pair in conditional
        if self.cause is TransitionCause.LATE_REGRESSION and not declared:
            observer.record_late_regression(self.current, self.target)
            return self.current
        if self.cause is not TransitionCause.LATE_REGRESSION and (
            ordinary_allowed or self.cause in conditional.get(pair, ())
        ):
            return self.target
        observer.increment(INVALID_TRANSITION_METRIC)
        raise InvalidTransition(f"{self.current} cannot transition to {self.target}")
