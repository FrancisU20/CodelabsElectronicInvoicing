from enum import StrEnum


class AlarmUrgency(StrEnum):
    MEDIUM = "media"
    HIGH = "alta"
    CRITICAL = "crítica"
