from enum import StrEnum


class DispatchDeferralReason(StrEnum):
    CONTEXT = "context"
    REGISTER = "register"
    ATTEMPT = "attempt"
    SLOT = "slot"
    NOT_BEFORE = "not_before"
