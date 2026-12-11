from enum import StrEnum

from invoicing.domain.dispatch.return_classification import ReturnClassification


class ReturnCode(StrEnum):
    MAXIMUM_SIZE_EXCEEDED = "26"
    ELECTRONIC_MEDIA_AGREEMENT_MISSING = "28"
    INVALID_DOCUMENT = "35"
    OBSOLETE_SCHEMA_VERSION = "36"
    ACCESS_KEY_REGISTERED = "43"
    SEQUENTIAL_REGISTERED = "45"
    UNKNOWN_DOCUMENT_TYPE = "47"
    UNKNOWN_XSD = "48"
    MISSING_WEB_SERVICE_ARGUMENTS = "49"
    INTERNAL_ERROR = "50"
    LATE_ISSUE_DATE = "65"
    INVALID_DATE = "67"
    ACCESS_KEY_PROCESSING = "70"
    INVALID_TRANSPORT_START_DATE = "82"
    INVALID_VAT_REFUND = "92"

    @property
    def classification(self) -> ReturnClassification:
        if self in {
            self.ACCESS_KEY_REGISTERED,
            self.SEQUENTIAL_REGISTERED,
            self.ACCESS_KEY_PROCESSING,
            self.INTERNAL_ERROR,
        }:
            return ReturnClassification.RECONCILE
        return ReturnClassification.RETURNED
