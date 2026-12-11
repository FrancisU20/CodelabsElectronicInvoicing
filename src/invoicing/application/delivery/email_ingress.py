from dataclasses import replace
from datetime import UTC

from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.email_event import EmailEvent
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.mail_reputation import MailReputation
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.delivery.unknown_delivery_attempt import UnknownDeliveryAttempt
from invoicing.domain.hashing.canonical_json import canonical_json_bytes
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.control_params import ControlParams
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.fault_injector import FaultInjector, FaultPoint
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.ingress_mode import IngressMode

AFTER_SUPPRESSION_BARRIER = FaultPoint("email.after_suppression_barrier")
AFTER_SUPPRESSION_PUT = FaultPoint("email.after_suppression_put")


class EmailIngress:
    def __init__(
        self,
        environment: FiscalEnvironment,
        control: ControlParams,
        objects: ObjectStore,
        suppressions: SuppressionStore,
        faults: FaultInjector,
        *,
        attempts: DeliveryAttemptIndex | None = None,
        clock: Clock,
        reputation: MailReputation | None = None,
    ) -> None:
        self._environment = environment
        self._control = control
        self._objects = objects
        self._suppressions = suppressions
        self._faults = faults
        self._attempts = attempts
        self._clock = clock
        self._reputation = reputation

    def receive(self, event: EmailEvent) -> None:
        if event.environment != self._environment:
            raise ValueError("Email event environment mismatch")
        self._persist_event(event, self._control.read_email_control(), self._attempts)

    def receive_bound(
        self, event: EmailEvent, provider: EmailProvider, attempts: DeliveryAttemptIndex
    ) -> None:
        if event.environment != self._environment:
            raise ValueError("Email event environment mismatch")
        control = self._control.read_email_control()
        bound: DeliveryAttemptIndex | None = None
        if control.ingress_mode == IngressMode.S3_THEN_TABLE:
            try:
                issuer = attempts.issuer(
                    event.environment, event.attempt_id, provider, event.recipient
                )
            except UnknownDeliveryAttempt:
                if not event.suppresses:
                    raise
            else:
                event = replace(event, issuer_id=issuer)
                bound = attempts
        self._persist_event(event, control, bound)
        if bound is not None and self._reputation is not None:
            started = bound.started_at(event.environment, event.attempt_id)
            self._reputation.record(
                event.issuer_id,
                event.attempt_id,
                started or event.occurred_at,
                event.status,
                legacy=started is None,
            )

    def _persist_event(
        self, event: EmailEvent, control: EmailControl, attempts: DeliveryAttemptIndex | None
    ) -> None:
        received = event.occurred_at.astimezone(UTC)
        prefix = (
            f"suppressions/gen-{control.ingress_generation}" if event.suppresses else "email-events"
        )
        key = f"{prefix}/{received:%Y/%m/%d/%H}/{event.event_id}.json"
        recipient = self._suppressions.fingerprint(event.recipient)
        record = canonical_json_bytes(
            {
                "environment": event.environment,
                "eventId": event.event_id,
                "deliveryAttemptId": event.attempt_id,
                "recipientHmac": recipient,
                "status": event.status,
                "at": received.isoformat(),
            }
        )
        apply = event.suppresses and control.ingress_mode == IngressMode.S3_THEN_TABLE
        if apply:
            self._suppressions.put_barrier(
                recipient, event.event_id, key, self._clock.now(), environment=self._environment
            )
            self._faults.hit(AFTER_SUPPRESSION_BARRIER)
        self._persist(key, record)
        if apply:
            self._faults.hit(AFTER_SUPPRESSION_PUT)
            self._suppressions.apply(recipient, event.event_id)
        if attempts is not None and control.ingress_mode == IngressMode.S3_THEN_TABLE:
            attempts.apply(event)

    def _persist(self, key: str, content: bytes) -> None:
        try:
            self._objects.put_if_absent(key, content)
        except PreconditionFailed:
            stored = self._objects.get(key)
            if stored is None or stored.content != content:
                raise
