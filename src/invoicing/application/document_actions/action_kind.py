from enum import StrEnum


class ActionKind(StrEnum):
    REDELIVERY = "REDELIVERY"
    CANCELLATION = "CANCELLATION"
    CANCELLATION_RESULT = "CANCELLATION_RESULT"

    @property
    def reference_field(self) -> str:
        return "deliveryRequestId" if self is ActionKind.REDELIVERY else "cancellationRef"

    @property
    def key_prefix(self) -> str:
        return {
            ActionKind.REDELIVERY: "DELIVREF",
            ActionKind.CANCELLATION: "CANCELREF",
            ActionKind.CANCELLATION_RESULT: "CANCELRESULT",
        }[self]
