from enum import StrEnum

from invoicing.domain.states.delivery_status import DeliveryStatus


class ReputationSignal(StrEnum):
    ACCEPTED = "accepted"
    BOUNCED = "bounced"
    COMPLAINED = "complained"

    @classmethod
    def for_status(cls, status: DeliveryStatus) -> tuple["ReputationSignal", ...]:
        if status == DeliveryStatus.BOUNCED:
            return cls.ACCEPTED, cls.BOUNCED
        if status == DeliveryStatus.COMPLAINED:
            return cls.ACCEPTED, cls.COMPLAINED
        if status in {DeliveryStatus.SENT, DeliveryStatus.DELIVERED, DeliveryStatus.DEFERRED}:
            return (cls.ACCEPTED,)
        return ()

    @property
    def counter(self) -> str:
        return COUNTERS[self]


COUNTERS = {
    ReputationSignal.ACCEPTED: "sends",
    ReputationSignal.BOUNCED: "bounces",
    ReputationSignal.COMPLAINED: "complaints",
}
