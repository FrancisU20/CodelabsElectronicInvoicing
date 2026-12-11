from datetime import UTC, datetime, timedelta

from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS
from invoicing.application.delivery.delivery_capacity_band import DeliveryCapacityBand
from invoicing.application.delivery.email_reputation_keys import suspension_key
from invoicing.application.due_index import epoch_ms
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.clock import Clock
from invoicing.ports.state.state_store import StateStore

STALE_AFTER = timedelta(hours=26)
LOW_CAPACITY_DIVISOR = 5
MILLISECONDS_PER_SECOND = 1_000
CAPACITY_BASIS = "BREVO_CREDITS"


class DeliveryCapacity:
    def __init__(
        self,
        store: StateStore,
        clock: Clock,
        credit_capacity: int,
        *,
        recipients: int = 1,
        notices: int = 2,
    ) -> None:
        if credit_capacity < 0 or min(recipients, notices) < 1:
            raise ValueError("Invalid delivery capacity configuration")
        self._store = store
        self._clock = clock
        self._capacity = credit_capacity
        self._credits_per_document = recipients * notices

    def read(self, issuer_id: str) -> dict[str, JsonValue]:
        suspended = self._store.get_strong(suspension_key(issuer_id)) is not None
        balance = self._store.get_strong(BREVO_CREDITS)
        attributes = balance.attributes if balance else {}
        stamp = attributes.get("reconciledAt")
        reconciled = stamp if type(stamp) is int else None
        remaining = attributes.get("remaining")
        return {
            "capacity": self._band(
                suspended, reconciled, remaining if type(remaining) is int else None
            ),
            "basis": CAPACITY_BASIS,
            "reconciledAt": datetime.fromtimestamp(
                reconciled / MILLISECONDS_PER_SECOND, UTC
            ).isoformat()
            if reconciled is not None
            else None,
        }

    def _band(
        self, suspended: bool, reconciled: int | None, remaining: int | None
    ) -> DeliveryCapacityBand:
        if suspended:
            return DeliveryCapacityBand.SUSPENDED
        if (
            not self._capacity
            or reconciled is None
            or remaining is None
            or reconciled < epoch_ms(self._clock.now() - STALE_AFTER)
        ):
            return DeliveryCapacityBand.UNKNOWN
        if remaining < self._credits_per_document:
            return DeliveryCapacityBand.EXHAUSTED
        if remaining * LOW_CAPACITY_DIVISOR < self._capacity:
            return DeliveryCapacityBand.LOW
        return DeliveryCapacityBand.SUFFICIENT
