from dataclasses import replace
from datetime import datetime, timedelta

from invoicing.application.delivery.defer_reason import DeferReason
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.due_index import epoch_ms
from invoicing.domain.ulid import derive_ulid

ATTEMPT_LEASE = timedelta(seconds=90)
QUOTA_RETRY = timedelta(minutes=5)
SUSPENSION_RETRY = timedelta(hours=1)


def deferral_deadline(now: datetime, reason: DeferReason) -> int:
    delay = SUSPENSION_RETRY if reason == DeferReason.ISSUER_SUSPENDED else QUOTA_RETRY
    return epoch_ms(now + delay)


def before_deadline(now: datetime, deadline: datetime | int) -> bool:
    if isinstance(deadline, datetime):
        return now < deadline
    return epoch_ms(now) < deadline


def successor(notice: DeliveryNotice, started: datetime, *, confirmed: bool) -> DeliveryNotice:
    cause = "rejected/1" if confirmed else "possible-duplicate"
    return replace(
        notice,
        retry_attempt_id=derive_ulid(started, f"{notice.intent_id}/{cause}"),
        confirmed_rejection=confirmed,
        resumed_attempt_id=None,
    )
