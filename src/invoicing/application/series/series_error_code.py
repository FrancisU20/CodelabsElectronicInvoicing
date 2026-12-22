from enum import StrEnum

from invoicing.domain.states.fiscal_status import FiscalStatus


class SeriesErrorCode(StrEnum):
    ALREADY_INITIALIZED = "SERIES_ALREADY_INITIALIZED"
    NUMBERING_LOCKED = "SERIES_NUMBERING_LOCKED"
    NUMBERING_REVIEW_REQUIRED = "SERIES_NUMBERING_REVIEW_REQUIRED"
    NOT_INITIALIZED = "SERIES_NOT_INITIALIZED"
    ALREADY_CLAIMED = "SEQUENTIAL_ALREADY_CLAIMED"
    EXHAUSTED = "SERIES_EXHAUSTED"
    DATE_ORDER_VIOLATION = "DATE_ORDER_VIOLATION"
    GAP_NOT_OPEN = "GAP_NOT_OPEN"
    BUSINESS_KEY_CONFLICT = "BUSINESS_KEY_CONFLICT"
    RESOLUTION_NOT_ENABLED = "RESOLUTION_NOT_ENABLED"


def conflict_code(status: str, code: object) -> SeriesErrorCode | None:
    if status == FiscalStatus.CONFLICT and isinstance(code, str) and code in SeriesErrorCode:
        return SeriesErrorCode(code)
    return None
