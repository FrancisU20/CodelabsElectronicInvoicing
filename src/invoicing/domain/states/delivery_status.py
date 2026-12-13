from __future__ import annotations

from enum import StrEnum
from types import MappingProxyType

from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_cause import TransitionCause
from invoicing.domain.states.transition_observer import TransitionObserver


class DeliveryStatus(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    UNCERTAIN = "UNCERTAIN"
    REJECTED = "REJECTED"
    DELIVERED = "DELIVERED"
    DEFERRED = "DEFERRED"
    DEFERRED_QUOTA = "DEFERRED_QUOTA"
    BOUNCED = "BOUNCED"
    COMPLAINED = "COMPLAINED"
    POSSIBLE_DUPLICATE = "POSSIBLE_DUPLICATE"
    PHYSICAL_DELIVERY = "PHYSICAL_DELIVERY"
    SUPPRESSED = "SUPPRESSED"

    @staticmethod
    def apply(event: Transition[DeliveryStatus], observer: TransitionObserver) -> DeliveryStatus:
        return event.resolve(ORDINARY_TRANSITIONS, CONDITIONAL_TRANSITIONS, observer)


ORDINARY_TRANSITIONS = MappingProxyType(
    {
        DeliveryStatus.PENDING: frozenset(
            {
                DeliveryStatus.SENT,
                DeliveryStatus.UNCERTAIN,
                DeliveryStatus.REJECTED,
                DeliveryStatus.DEFERRED_QUOTA,
                DeliveryStatus.SUPPRESSED,
                DeliveryStatus.PHYSICAL_DELIVERY,
            }
        ),
        DeliveryStatus.UNCERTAIN: frozenset(
            {
                DeliveryStatus.SENT,
                DeliveryStatus.DELIVERED,
                DeliveryStatus.BOUNCED,
                DeliveryStatus.COMPLAINED,
                DeliveryStatus.POSSIBLE_DUPLICATE,
            }
        ),
        DeliveryStatus.SENT: frozenset(
            {
                DeliveryStatus.DELIVERED,
                DeliveryStatus.DEFERRED,
                DeliveryStatus.BOUNCED,
                DeliveryStatus.COMPLAINED,
            }
        ),
        DeliveryStatus.DEFERRED: frozenset({DeliveryStatus.DELIVERED, DeliveryStatus.BOUNCED}),
        DeliveryStatus.DELIVERED: frozenset({DeliveryStatus.COMPLAINED}),
        DeliveryStatus.DEFERRED_QUOTA: frozenset({DeliveryStatus.PHYSICAL_DELIVERY}),
        DeliveryStatus.BOUNCED: frozenset({DeliveryStatus.PHYSICAL_DELIVERY}),
        DeliveryStatus.SUPPRESSED: frozenset({DeliveryStatus.PHYSICAL_DELIVERY}),
    }
)

CONDITIONAL_TRANSITIONS = MappingProxyType(
    {
        (DeliveryStatus.DEFERRED_QUOTA, DeliveryStatus.PENDING): frozenset(
            {
                TransitionCause.QUOTA_RELOADED,
            }
        ),
    }
)
