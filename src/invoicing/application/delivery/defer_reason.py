from enum import StrEnum


class DeferReason(StrEnum):
    QUOTA = "QUOTA"
    ISSUER_SUSPENDED = "ISSUER_SUSPENDED"
