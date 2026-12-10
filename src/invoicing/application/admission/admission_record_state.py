from enum import StrEnum


class AdmissionRecordState(StrEnum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    ABANDONED = "ABANDONED"
