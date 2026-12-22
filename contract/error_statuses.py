from invoicing.application.admission import admission_error
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.handlers import feed_handler, m2m_handler
from invoicing.handlers.invoice_handler import ADMISSION_ERROR_RESPONSES

CONFLICTS = (
    admission_error.KEY_REUSED,
    admission_error.BUSINESS_CONFLICT,
    admission_error.ABANDONED,
    SeriesErrorCode.EXHAUSTED,
)
ERROR_STATUSES: dict[str, int] = {
    **dict.fromkeys(SigningErrorCode, 422),
    **dict.fromkeys(CONFLICTS, 409),
    **{code: status for code, (status, _) in ADMISSION_ERROR_RESPONSES.items()},
    **feed_handler.ERROR_STATUS,
    **{str(code): status for code, status in m2m_handler.STATUS.items()},
}
