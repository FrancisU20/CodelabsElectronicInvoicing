from datetime import UTC, datetime
from hmac import compare_digest

from invoicing.application.delivery.brevo_watch import watch
from invoicing.application.delivery.delivery_journal import delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.email_event import EmailEvent
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.recipient_cipher import RecipientCipher
from invoicing.application.delivery.simulated_recipient import simulated_recipient
from invoicing.application.delivery.unknown_delivery_attempt import UnknownDeliveryAttempt
from invoicing.application.document_effects import ABSENT
from invoicing.application.due_index import epoch_ms
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.delivery_status import ORDINARY_TRANSITIONS, DeliveryStatus
from invoicing.domain.states.transition import Transition
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict


class DeliveryAttemptIndex:
    def __init__(
        self, store: StateStore, cipher: RecipientCipher, observer: TransitionObserver
    ) -> None:
        self._store = store
        self._cipher = cipher
        self._observer = observer

    def register(
        self, notice: DeliveryNotice, provider: EmailProvider, *, started: datetime | None = None
    ) -> None:
        if notice.recipient is None:
            raise ValueError("An email attempt requires a recipient")
        key = _attempt(notice.progress.target.environment, notice.attempt_id)
        ledger = delivery_key(notice)
        recipient = (
            simulated_recipient(notice.recipient, notice.attempt_id)
            if provider == EmailProvider.SIMULATOR
            else notice.recipient
        )
        item = StateItem(
            key,
            {
                "issuerId": notice.progress.target.issuer_id,
                "recipientHmac": self._cipher.fingerprint(recipient),
                "provider": provider,
                "deliveryPartition": ledger.partition_key,
                "deliverySort": ledger.sort_key,
                **({"startedAt": epoch_ms(started)} if started is not None else {}),
            },
        )
        tracking = watch(notice, provider, started)
        try:
            self._store.transact((StatePut(item, (ABSENT,)), *tracking))
        except PreconditionFailed:
            if self._store.get_strong(key) != item:
                raise
            if tracking:
                marker = self._store.get_strong(tracking[0].key)
                if marker is None:
                    self._store.transact(tracking)
                elif marker != tracking[0].state_item:
                    raise ValueError("Conflicting Brevo tracking evidence") from None

    def brevo_fingerprint(self, notice: DeliveryNotice, started: int) -> str:
        target = notice.progress.target
        row = self._read(target.environment, notice.attempt_id).attributes
        ledger = delivery_key(notice)
        fingerprint = row.get("recipientHmac")
        if (
            row.get("provider") != EmailProvider.BREVO
            or row.get("issuerId") != target.issuer_id
            or row.get("deliveryPartition") != ledger.partition_key
            or row.get("deliverySort") != ledger.sort_key
            or row.get("startedAt") != started
            or not isinstance(fingerprint, str)
        ):
            raise ValueError("Brevo tracking scope mismatch")
        return fingerprint

    def issuer(
        self,
        environment: FiscalEnvironment,
        attempt_id: str,
        provider: EmailProvider,
        recipient: str,
    ) -> str:
        row = self._read(environment, attempt_id)
        fingerprint = row.attributes.get("recipientHmac")
        issuer = row.attributes.get("issuerId")
        if (
            not isinstance(issuer, str)
            or row.attributes.get("provider") not in (provider, EmailProvider.SIMULATOR)
            or not isinstance(fingerprint, str)
            or not compare_digest(fingerprint, self._cipher.fingerprint(recipient))
        ):
            raise ValueError("Event is outside its email attempt scope")
        return issuer

    def started_at(self, environment: FiscalEnvironment, attempt_id: str) -> datetime | None:
        row = self._read(environment, attempt_id)
        started = row.attributes.get("startedAt")
        return datetime.fromtimestamp(started / 1_000, UTC) if type(started) is int else None

    def apply(self, event: EmailEvent) -> None:
        row = self._read(event.environment, event.attempt_id)
        self._transition(row, event.status, event.event_id)

    def replay(self, environment: FiscalEnvironment, evidence: dict[str, JsonValue]) -> None:
        match evidence:
            case {
                "environment": scope,
                "eventId": str(event_id),
                "deliveryAttemptId": str(attempt_id),
                "recipientHmac": str(fingerprint),
                "status": str(status),
            } if scope == environment:
                row = self._read(environment, attempt_id)
                expected = row.attributes.get("recipientHmac")
                if not isinstance(expected, str) or not compare_digest(expected, fingerprint):
                    raise ValueError("Delivery event fingerprint mismatch")
                self._transition(row, DeliveryStatus(status), event_id)
            case _:
                raise ValueError("Invalid delivery event")

    def _transition(self, row: StateItem, target: DeliveryStatus, event_id: str) -> None:
        key, status = self._status(row)
        if status == DeliveryStatus.DEFERRED_QUOTA:
            raise WriteConflict("Delivery attempt outcome is not committed yet")
        if target not in ORDINARY_TRANSITIONS.get(status, ()):
            return
        updated = DeliveryStatus.apply(Transition(status, target), self._observer)
        patch = StatePatch(
            key,
            StateChanges(assign={"status": updated, "eventId": event_id}),
            (StateCondition(equal={"status": status}),),
        )
        self._store.transact((patch,))

    def pending(
        self, environment: FiscalEnvironment, attempt: str, provider: EmailProvider
    ) -> bool:
        row = self._read(environment, attempt)
        if row.attributes.get("provider") != provider:
            raise ValueError("Delivery provider mismatch")
        return self._status(row)[1] in (DeliveryStatus.UNCERTAIN, DeliveryStatus.SENT)

    def _status(self, row: StateItem) -> tuple[StateKey, DeliveryStatus]:
        partition, sort_key = (
            row.attributes.get("deliveryPartition"),
            row.attributes.get("deliverySort"),
        )
        if not isinstance(partition, str) or not isinstance(sort_key, str):
            raise ValueError("Invalid delivery attempt index")
        key = StateKey(partition, sort_key)
        current = self._store.get_strong(key)
        if current is None:
            raise WriteConflict("Delivery attempt outcome is not committed yet")
        raw = current.attributes.get("status")
        if not isinstance(raw, str) or raw not in DeliveryStatus:
            raise ValueError("Invalid delivery status")
        status = DeliveryStatus(raw)
        return key, status

    def _read(self, environment: FiscalEnvironment, attempt_id: str) -> StateItem:
        row = self._store.get_strong(_attempt(environment, attempt_id))
        if row is None:
            raise UnknownDeliveryAttempt("Unknown delivery attempt")
        return row


def _attempt(environment: FiscalEnvironment, attempt: str) -> StateKey:
    return StateKey(f"EMAIL_ATTEMPT#{environment}#{attempt}", "STATE")
