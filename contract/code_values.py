from invoicing.application.feed.feed_event_type import FeedEventType
from invoicing.application.feed.feed_keys import PAGE_LIMIT
from invoicing.application.security.download_variant import DownloadVariant
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.admission_key import IDEMPOTENCY_KEY
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus

CODE_VALUES: dict[str, JsonValue] = {
    "conflict_codes": [
        SeriesErrorCode.ALREADY_CLAIMED,
        SeriesErrorCode.EXHAUSTED,
        SeriesErrorCode.DATE_ORDER_VIOLATION,
    ],
    "download_variants": list(DownloadVariant),
    "feed_event_types": list(FeedEventType),
    "fiscal_statuses": [
        status for status in FiscalStatus if status is not FiscalStatus.ADMISSION_PENDING
    ],
    "idempotency_key": f"^{IDEMPOTENCY_KEY.pattern}$",
    "invoice_document_type": DocumentFamily.INVOICE,
    "page_limit": PAGE_LIMIT,
}
