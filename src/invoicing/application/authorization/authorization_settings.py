from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from secrets import randbelow

AUTHORIZATION_OPERATION = "AUTHORIZATION"
AUTHORIZE_OPERATION = "autorizacionComprobante"
NEXT_POLL = "nextAuthorizationAt"
BASE = "authorizationBaseAt"
HELD = "authorizationHoldsTurn"
QUERY_COUNT = "authorizationQueries"
ALERT_AT = "reconcileAlertAt"
ESCALATE_AT = "reconcileEscalateAt"
ALERTED_AT = "reconcileAlertedAt"
ESCALATED_AT = "reconcileEscalatedAt"


def _jitter() -> float:
    return randbelow(1001) / 1000


@dataclass(frozen=True, slots=True)
class AuthorizationSettings:
    first: timedelta = timedelta(seconds=5)
    initial: timedelta = timedelta(seconds=30)
    maximum: timedelta = timedelta(minutes=15)
    escalated: timedelta = timedelta(hours=1)
    alert_after: timedelta = timedelta(hours=1)
    escalate_after: timedelta = timedelta(hours=24)
    jitter: Callable[[], float] = _jitter
    jitter_fraction: float = 0.20

    def interval(self, completed: int, escalated: bool) -> timedelta:
        if escalated:
            return self.escalated
        delay: timedelta = min(self.maximum, self.initial * 2 ** max(0, min(completed - 1, 30)))
        return min(self.maximum, delay * (1 + self.jitter_fraction * self.jitter()))
