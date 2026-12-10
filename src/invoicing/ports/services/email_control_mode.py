from enum import StrEnum


class EmailControlMode(StrEnum):
    OPEN = "OPEN"
    PAUSED_RESTORE = "PAUSED_RESTORE"
    FORCE_BREVO = "FORCE_BREVO"
