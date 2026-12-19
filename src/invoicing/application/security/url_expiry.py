from datetime import datetime
from math import floor

from invoicing.application.security.access_error import AccessError
from invoicing.application.security.access_error_code import AccessErrorCode

SIGNED_URL_SECONDS = 300


def remaining_url_seconds(checked_at: datetime, now: datetime) -> int:
    elapsed = max(0.0, (now - checked_at).total_seconds())
    expires = floor(SIGNED_URL_SECONDS - elapsed)
    if expires <= 0:
        raise AccessError(AccessErrorCode.AUTHORIZATION_UNAVAILABLE)
    return expires
