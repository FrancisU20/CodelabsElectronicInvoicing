from datetime import datetime, timedelta

from invoicing.application.due_index import epoch_ms
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey

CREDIT_PERCENT = "BrevoCreditPercent"
BREVO_CREDITS = StateKey("CREDITS#BREVO", "BALANCE")
RESERVATION_PARTITION = "CREDIT_RESERVATIONS#BREVO"
RESERVATION_TTL = timedelta(days=2)
PROVIDER_LAG = timedelta(minutes=15)
RECONCILED_AT = "reconciledAt"
BALANCE_FRESHNESS = timedelta(hours=2, minutes=30)


def ledger_version(row: StateItem | None) -> int | None:
    version = row.attributes.get("version") if row else None
    if version is None or type(version) is int and version >= 0:
        return version
    raise ValueError("Invalid Brevo ledger version")


def credit_percent(row: StateItem | None, capacity: int, now: datetime) -> float | None:
    fields = row.attributes if row else {}
    remaining, reconciled = fields.get("remaining"), fields.get(RECONCILED_AT)
    if (
        type(remaining) is not int
        or type(reconciled) is not int
        or capacity <= 0
        or reconciled < epoch_ms(now - BALANCE_FRESHNESS)
    ):
        return None
    return 100 * remaining / capacity


def version_condition(version: int | None, *, remaining: int | None = None) -> StateCondition:
    equal = {"version": version} if version is not None else {}
    if remaining is not None:
        equal["remaining"] = remaining
    absent = frozenset({"version"}) if version is None else frozenset()
    return StateCondition(equal={**equal}, absent=absent)


def reservation_prefix(instant: datetime) -> str:
    return f"AT#{epoch_ms(instant):013d}"
