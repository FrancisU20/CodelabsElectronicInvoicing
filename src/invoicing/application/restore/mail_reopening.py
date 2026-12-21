from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from invoicing.application.delivery.brevo_poll import BrevoPoll
from invoicing.application.delivery.brevo_watch import PRODUCTION
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal
from invoicing.application.delivery.email_event import EmailEvent
from invoicing.application.delivery.email_ingress import EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.mail_reputation import MailReputation
from invoicing.application.delivery.suppression_replay import SuppressionReplay
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.restore.delivery_evidence import DeliveryEvidence
from invoicing.application.restore.ingress_cutover import IngressCutover
from invoicing.application.restore.provider_list import ProviderList
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.domain.ulid import derive_ulid
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.brevo_event_report import BrevoEventReport
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.fault_injector import FaultInjector
from invoicing.ports.services.restore_control import RestoreControl
from invoicing.ports.state.state_key import StateKey

LIST_OVERLAP = timedelta(hours=1)
PROVIDERS = (EmailProvider.SES, EmailProvider.BREVO)


@dataclass(frozen=True)
class MailReopening:
    cut: IngressCutover
    changes: Callable[[EmailProvider, datetime], ProviderList | None]
    observer: TransitionObserver
    faults: FaultInjector
    brevo: tuple[str, BrevoEventReport] | None = None

    def require_control(self, controls: RestoreControl) -> EmailControl:
        self.cut.require_destination()
        current = controls.read_current_email_control()
        if current == self.cut.target:
            return current
        if (
            current.mode != EmailControlMode.OPEN
            or current.ingress_mode != self.cut.target.ingress_mode
            or current.ingress_generation != self.cut.target.ingress_generation
            or not (current.ses_enabled or current.brevo_enabled)
        ):
            raise ValueError("Invalid recovery provider control")
        return current

    def _catch_up(self, objects: ObjectStore, controls: RestoreControl, clock: Clock) -> None:
        recovery = self.cut.recovery
        if recovery.run.environment != PRODUCTION:
            return
        tracking = tuple(
            key
            for key, expires in recovery.tables.inventory(recovery.destination)
            if key.partition_key.startswith(f"BREVO_REPORT#{PRODUCTION}#")
            and key.sort_key.startswith("AT#")
        )
        if not tracking:
            return
        poll = self._recovery_poll(objects, controls, clock)

        def reconcile(key: StateKey) -> None:
            reference = poll.store.get_strong(key)
            if reference is None:
                raise ValueError("Brevo recovery reference changed")
            poll.recover(reference, self.cut.target.ingress_generation)

        tuple(map(reconcile, tracking))

    def _recovery_poll(
        self, objects: ObjectStore, controls: RestoreControl, clock: Clock
    ) -> BrevoPoll:
        recovery = self.cut.recovery
        if self.brevo is None:
            raise ValueError("Brevo recovery binding required")
        issuer, provider = self.brevo
        store = recovery.tables.state(recovery.destination)
        attempts = DeliveryAttemptIndex(store, self.cut.cipher, self.observer)
        ingress = EmailIngress(
            PRODUCTION,
            controls,
            objects,
            SuppressionStore(store, self.cut.cipher),
            self.faults,
            clock=clock,
            reputation=MailReputation(
                store, PRODUCTION, clock, self.observer.increment, self.faults
            ),
        )
        return BrevoPoll(
            issuer=issuer,
            store=store,
            clock=clock,
            control=controls,
            metric=self.observer.increment,
            attempts=attempts,
            ingress=ingress,
            journal=DeliveryJournal(objects, self.cut.cipher),
            reports=provider,
        )

    def clean_pass(self, objects: ObjectStore, controls: RestoreControl, clock: Clock) -> int:
        self._catch_up(objects, controls, clock)
        recovery = self.cut.recovery
        store = recovery.tables.state(recovery.destination)
        replay = SuppressionReplay(
            recovery.run.environment, objects, SuppressionStore(store, self.cut.cipher)
        )
        active = (self.cut.target.ingress_generation,)
        repaired = replay.scan(active)
        if repaired.enumerated != repaired.applied:
            raise ValueError("Incomplete C2 suppression replay")
        verified = replay.scan(active, verify_only=True)
        if verified.enumerated != verified.applied:
            raise ValueError("C2 requires another pass")
        return verified.applied

    def ready(
        self, objects: ObjectStore, controls: RestoreControl, clock: Clock
    ) -> dict[EmailProvider, int]:
        recovery = self.cut.recovery
        store = recovery.tables.state(recovery.destination)
        ingress = EmailIngress(
            recovery.run.environment,
            controls,
            objects,
            SuppressionStore(store, self.cut.cipher),
            self.faults,
            clock=clock,
        )
        imported = {
            provider: count
            for provider in PROVIDERS
            if (count := self._merge(provider, ingress)) is not None
        }
        attempts = DeliveryAttemptIndex(store, self.cut.cipher, self.observer)
        evidence = DeliveryEvidence(objects, attempts)
        evidence.reconcile(recovery.run.environment, suppressions=True)
        pending = evidence.pending(recovery.run)
        return {provider: count for provider, count in imported.items() if provider not in pending}

    def _merge(self, provider: EmailProvider, ingress: EmailIngress) -> int | None:
        run = self.cut.recovery.run
        since = run.point - LIST_OVERLAP
        changes = self.changes(provider, since)
        if changes is None:
            return None
        if changes.provider != provider or changes.since > since:
            raise ValueError("Incomplete provider window")

        def block(entry: tuple[str, datetime]) -> int:
            recipient, stamp = entry
            if not recipient.strip() or stamp.utcoffset() is None:
                raise ValueError("Invalid provider suppression")
            fingerprint = self.cut.cipher.fingerprint(recipient)
            event = derive_ulid(stamp, f"blocked/{run.environment}/{provider}/{fingerprint}")
            ingress.receive(
                EmailEvent(run.environment, "", event, "", recipient, DeliveryStatus.BOUNCED, stamp)
            )
            return 1

        count = sum(map(block, changes.blocked))
        return count if changes.complete is True else None
