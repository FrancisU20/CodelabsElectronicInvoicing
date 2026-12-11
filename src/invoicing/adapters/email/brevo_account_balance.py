from decimal import Decimal, InvalidOperation
from json import loads

import httpx

from invoicing.ports.services.brevo_balance_unavailable import BrevoBalanceUnavailable

ACCOUNT_URL = "https://api.brevo.com/v3/account"
MAIL_PLANS = frozenset({"free", "subscription", "payAsYouGo"})
THROTTLED_STATUS = 429


class BrevoAccountBalance:
    def __init__(self, key: str | None, transport: httpx.BaseTransport | None = None) -> None:
        self._key = key
        self._transport = transport

    def read(self) -> int | BrevoBalanceUnavailable:
        if not self._key:
            return BrevoBalanceUnavailable.SKIPPED
        try:
            with httpx.Client(
                transport=self._transport,
                timeout=httpx.Timeout(4, connect=2),
                trust_env=False,
                follow_redirects=False,
            ) as client:
                reply = client.get(ACCOUNT_URL, headers={"api-key": self._key})
            if reply.status_code == THROTTLED_STATUS:
                return BrevoBalanceUnavailable.THROTTLED
            if reply.status_code == httpx.codes.OK:
                payload: object = loads(reply.content, parse_float=Decimal)
                return _balance(payload)
        except (httpx.RequestError, ValueError, InvalidOperation, OverflowError, RecursionError):
            return BrevoBalanceUnavailable.INVALID
        return BrevoBalanceUnavailable.INVALID


def _balance(payload: object) -> int | BrevoBalanceUnavailable:
    match payload:
        case {"plan": list(plans)}:
            if any(not isinstance(plan, dict) for plan in plans):
                return BrevoBalanceUnavailable.INVALID
            credits = tuple(
                plan.get("credits")
                for plan in plans
                if plan.get("creditsType") == "sendLimit"
                and isinstance(kind := plan.get("type"), str)
                and kind in MAIL_PLANS
            )
            if not credits or not all(_valid(credit) for credit in credits):
                return BrevoBalanceUnavailable.INVALID
            return int(sum(map(Decimal, credits)))
        case _:
            return BrevoBalanceUnavailable.INVALID


def _valid(value: object) -> bool:
    return (
        type(value) is int
        and value >= 0
        or isinstance(value, Decimal)
        and value.is_finite()
        and value >= 0
    )
