from enum import StrEnum


class BrevoBalanceUnavailable(StrEnum):
    SKIPPED = "BrevoReconcileSkipped"
    INVALID = "BrevoReconcileInvalid"
    THROTTLED = "BrevoReconcileThrottled"
