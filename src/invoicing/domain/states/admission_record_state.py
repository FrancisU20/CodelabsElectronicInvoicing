from __future__ import annotations

from enum import StrEnum

from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver


class AdmissionRecordState(StrEnum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    ABANDONED = "ABANDONED"

    @staticmethod
    def apply(
        event: Transition[AdmissionRecordState], observer: TransitionObserver
    ) -> AdmissionRecordState:
        return event.resolve(
            {
                AdmissionRecordState.PENDING: frozenset(
                    {AdmissionRecordState.ACTIVE, AdmissionRecordState.ABANDONED}
                )
            },
            {},
            observer,
        )
