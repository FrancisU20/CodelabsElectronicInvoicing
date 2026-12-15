from __future__ import annotations

from enum import StrEnum

from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver


class AdmissionRecordState(StrEnum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    ABANDONED = "ABANDONED"
    SUPERSEDED = "SUPERSEDED"

    @staticmethod
    def apply(
        event: Transition[AdmissionRecordState], observer: TransitionObserver
    ) -> AdmissionRecordState:
        return event.resolve(
            {
                AdmissionRecordState.PENDING: frozenset(
                    {
                        AdmissionRecordState.ACTIVE,
                        AdmissionRecordState.ABANDONED,
                        AdmissionRecordState.SUPERSEDED,
                    }
                )
            },
            {},
            observer,
        )
