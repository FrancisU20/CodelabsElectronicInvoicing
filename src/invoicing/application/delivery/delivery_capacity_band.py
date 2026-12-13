from enum import StrEnum


class DeliveryCapacityBand(StrEnum):
    SUSPENDED = "SUSPENDED"
    UNKNOWN = "UNKNOWN"
    EXHAUSTED = "EXHAUSTED"
    LOW = "LOW"
    SUFFICIENT = "SUFFICIENT"
