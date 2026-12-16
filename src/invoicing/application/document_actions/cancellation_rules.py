from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.credit_note_limit import (
    RESERVED_CREDIT_CENTS,
    RESERVED_DEBIT_CENTS,
)
from invoicing.application.document_actions.action_request import ActionRequest
from invoicing.application.document_actions.cancellation_state import CancellationState
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.domain.document_family import DocumentFamily
from invoicing.ports.state.state_value import StateScalar, StateValue

DOCUMENT_NOT_CANCELLABLE = "DOCUMENT_NOT_CANCELLABLE"
DOCUMENT_HAS_CREDIT_NOTES = "DOCUMENT_HAS_CREDIT_NOTES"
DOCUMENT_HAS_DEBIT_NOTES = "DOCUMENT_HAS_DEBIT_NOTES"
CANCELLATION_RESULT_CONFLICT = "CANCELLATION_RESULT_CONFLICT"
FINAL_CONSUMER_RESTRICTION = date(2026, 1, 1)
CANCELLATION_DAY = 7
ACCEPTANCE_BUSINESS_DAYS = 5
ECUADOR = ZoneInfo("America/Guayaquil")


def check_cancellation_source(fields: dict[str, StateValue], issued: date) -> None:
    partition = fields.get("seriesKey")
    if not isinstance(partition, str):
        raise AdmissionError(UNAVAILABLE)
    if (
        SeriesIdentity.read(partition).document_type == DocumentFamily.INVOICE
        and issued >= FINAL_CONSUMER_RESTRICTION
    ):
        buyer_type = fields.get("tipoIdentificacionComprador")
        if not isinstance(buyer_type, str):
            raise AdmissionError(UNAVAILABLE)
        if buyer_type == "07":
            raise AdmissionError(DOCUMENT_NOT_CANCELLABLE)


def cancellation_credit_condition(fields: dict[str, StateValue]) -> dict[str, StateScalar]:
    partition = fields.get("seriesKey")
    if not isinstance(partition, str):
        raise AdmissionError(UNAVAILABLE)
    if SeriesIdentity.read(partition).document_type != DocumentFamily.INVOICE:
        return {}
    if fields.get(RESERVED_CREDIT_CENTS) != 0:
        raise AdmissionError(DOCUMENT_HAS_CREDIT_NOTES)
    if fields.get(RESERVED_DEBIT_CENTS, 0) != 0:
        raise AdmissionError(DOCUMENT_HAS_DEBIT_NOTES)
    if RESERVED_DEBIT_CENTS in fields:
        return {RESERVED_CREDIT_CENTS: 0, RESERVED_DEBIT_CENTS: 0}
    return {RESERVED_CREDIT_CENTS: 0}


def require_expirable(request: ActionRequest, fields: dict[str, StateValue], now: datetime) -> None:
    if request.payload.get("outcome") != CancellationState.EXPIRED:
        return
    partition = fields.get("seriesKey")
    if not isinstance(partition, str) or SeriesIdentity.read(partition).document_type not in {
        DocumentFamily.CREDIT_NOTE,
        DocumentFamily.DEBIT_NOTE,
    }:
        raise AdmissionError(CANCELLATION_RESULT_CONFLICT)

    requested_at = fields.get("cancellationRequestedAt")
    if not isinstance(requested_at, str):
        raise AdmissionError(CANCELLATION_RESULT_CONFLICT)
    requested = datetime.fromisoformat(requested_at).astimezone(ECUADOR).date()
    earliest = _weekday_deadline(requested, ACCEPTANCE_BUSINESS_DAYS)
    if now.astimezone(ECUADOR).date() <= earliest:
        raise AdmissionError(CANCELLATION_RESULT_CONFLICT)


def _weekday_deadline(start: date, remaining: int) -> date:
    if remaining == 0:
        return start
    following = start + timedelta(days=1)
    return _weekday_deadline(following, remaining - int(following.weekday() < 5))


def nominal_deadline(issued: date) -> date:
    following_month = 1 if issued.month == 12 else issued.month + 1
    return date(issued.year + int(following_month == 1), following_month, CANCELLATION_DAY)
