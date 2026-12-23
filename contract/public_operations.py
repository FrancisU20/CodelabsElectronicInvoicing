from contract.public_operation import PublicOperation
from invoicing.application.admission import admission_error
from invoicing.application.feed import feed_error
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.signing.signing_error_code import SigningErrorCode

CLIENT_ERRORS = (
    AccessErrorCode.INVALID_TOKEN,
    AccessErrorCode.INSUFFICIENT_SCOPE,
    AccessErrorCode.CLIENT_DISABLED,
    AccessErrorCode.AUTHORIZATION_UNAVAILABLE,
)
ISSUER_ERRORS = (*CLIENT_ERRORS, AccessErrorCode.ISSUER_NOT_PERMITTED)
FEED_ERRORS = (
    *ISSUER_ERRORS,
    AccessErrorCode.INVALID_REQUEST,
    feed_error.INVALID_REQUEST,
    feed_error.INVALID_CURSOR,
    feed_error.RESYNC_REQUIRED,
    feed_error.UNAVAILABLE,
)

PUBLIC_OPERATIONS = {
    "createInvoice": PublicOperation(
        "POST /v1/issuers/{issuerId}/invoices",
        (
            *ISSUER_ERRORS,
            admission_error.INVALID_REQUEST,
            admission_error.KEY_REUSED,
            admission_error.BUSINESS_CONFLICT,
            admission_error.IN_PROGRESS,
            admission_error.ABANDONED,
            SeriesErrorCode.EXHAUSTED,
            SeriesErrorCode.DATE_ORDER_VIOLATION,
            admission_error.DOCUMENT_TOO_LARGE,
            admission_error.VAT_RATE_MISMATCH,
            SigningErrorCode.INVALID_INVOICE,
            SigningErrorCode.RIMPE_PROFILE_NOT_ENABLED,
            admission_error.UNAVAILABLE,
        ),
    ),
    "getDocument": PublicOperation(
        "GET /v1/documents/{documentId}",
        (
            *CLIENT_ERRORS,
            AccessErrorCode.INVALID_REQUEST,
            AccessErrorCode.NOT_FOUND,
            admission_error.NOT_CONFIRMED,
            admission_error.UNAVAILABLE,
        ),
    ),
    "createDownloadUrl": PublicOperation(
        "POST /v1/documents/{documentId}/download-urls",
        (
            *CLIENT_ERRORS,
            AccessErrorCode.INVALID_REQUEST,
            AccessErrorCode.NOT_FOUND,
            AccessErrorCode.ARTIFACT_NOT_AVAILABLE,
            admission_error.NOT_CONFIRMED,
        ),
    ),
    "listChanges": PublicOperation("GET /v1/issuers/{issuerId}/changes", FEED_ERRORS),
    "getSnapshot": PublicOperation(
        "GET /v1/issuers/{issuerId}/snapshot",
        (*FEED_ERRORS, feed_error.SNAPSHOT_NOT_READY),
    ),
}
