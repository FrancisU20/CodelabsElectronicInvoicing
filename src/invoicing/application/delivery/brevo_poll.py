from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.brevo_watch import PRODUCTION, due_key, partition
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.email_event import EmailEvent
from invoicing.application.delivery.email_ingress import EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.document_effects import ABSENT
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import epoch_ms
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.ulid import derive_ulid
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.brevo_event_report import BrevoEventReport, ReportEntry
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.control_params import ControlParams
from invoicing.ports.services.ingress_mode import IngressMode
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

POLL_EVENT = {"operation": "brevo-events"}
HEALTHY = "BrevoEventsCurrent"
FAILED = "BrevoReportFailed"
BATCH_SIZE = 12
BUDGET = timedelta(seconds=35)
MONITOR = timedelta(days=88)
LAG_LIMIT = timedelta(minutes=10)


@dataclass(frozen=True, slots=True, kw_only=True)
class BrevoPoll:
    issuer: str
    store: StateStore
    attempts: DeliveryAttemptIndex
    journal: DeliveryJournal
    reports: BrevoEventReport
    ingress: EmailIngress
    control: ControlParams
    clock: Clock
    metric: Callable[[str], None]

    def run(self) -> None:
        generation = self._generation()
        if generation is None:
            return
        now = self.clock.now()
        upper = due_key(self.issuer, now, "~").sort_key
        rows = self.store.query_strong(
            StateRange(partition(self.issuer), "AT#", upper), limit=BATCH_SIZE
        )
        cutoff = due_key(self.issuer, now - LAG_LIMIT, "~").sort_key
        outcomes = tuple(self._process(row, now + BUDGET, generation) for row in rows.items)
        if all(outcomes) and all(row.key.sort_key > cutoff for row in rows.items):
            self.metric(HEALTHY)

    def _generation(self) -> int | None:
        settings = self.control.read_email_control()
        if settings.ingress_mode != IngressMode.S3_THEN_TABLE:
            return None
        return settings.ingress_generation

    def _process(self, row: StateItem, deadline: datetime, generation: int) -> bool:
        if self.clock.now() >= deadline or self._generation() != generation:
            return False
        try:
            delay = self._collect(row)
            failures = 0
        except (ValueError, WriteConflict, PreconditionFailed, OverflowError):
            self.metric(FAILED)
            previous = row.attributes.get("failures", 0)
            failures = min(6, previous + 1) if isinstance(previous, int) else 1
            delay = timedelta(minutes=2**failures)
        if self._generation() != generation:
            return False
        self._advance(row, delay, failures)
        return failures == 0

    def recover(self, row: StateItem, generation: int) -> None:
        if self._generation() != generation:
            raise ValueError("Invalid Brevo recovery generation")
        self._collect(row, recovering=True)
        if self._generation() != generation:
            raise ValueError("Changed Brevo recovery generation")

    def _collect(self, row: StateItem, *, recovering: bool = False) -> timedelta | None:
        notice, started = _binding(row, self.issuer)
        fingerprint = self.attempts.brevo_fingerprint(notice, started)
        timestamp = self.journal.started_at(notice)
        if timestamp is None or epoch_ms(timestamp) != started:
            raise ValueError("Brevo attempt time mismatch")
        identity = self.journal.brevo_message(notice, fingerprint)
        if identity is None:
            return None
        age = self.clock.now() - timestamp
        if age > timedelta(days=89):
            raise ValueError("Brevo report coverage expired")
        records = self.reports.read(identity)
        events = tuple(self._event(notice.attempt_id, record) for record in records)
        ordered = sorted(events, key=lambda event: event.occurred_at)
        tuple(map(self._receive, ordered))
        if any(event.suppresses for event in events):
            return None
        delivered = any(event.status == DeliveryStatus.DELIVERED for event in events)
        if not delivered and (recovering or age > LAG_LIMIT):
            raise ValueError("Missing final Brevo outcome")
        if age >= MONITOR:
            return None
        if age < timedelta(hours=1):
            return timedelta(minutes=5)
        return timedelta(hours=6)

    def _receive(self, event: EmailEvent) -> None:
        self.ingress.receive_bound(event, EmailProvider.BREVO, self.attempts)

    def _event(self, attempt: str, entry: ReportEntry) -> EmailEvent:
        address, status, instant = entry
        if self.attempts.issuer(PRODUCTION, attempt, EmailProvider.BREVO, address) != self.issuer:
            raise ValueError("Invalid Brevo recipient binding")
        identity = derive_ulid(
            instant, f"BREVO/{attempt}/{status}/{instant.astimezone(UTC).isoformat()}"
        )
        return EmailEvent(PRODUCTION, self.issuer, identity, attempt, address, status, instant)

    def _advance(self, row: StateItem, delay: timedelta | None, failures: int) -> None:
        attempt = row.attributes["attempt"]
        if not isinstance(attempt, str):
            raise ValueError("Invalid tracking identifier")
        remove = StateDelete(row.key, (StateCondition(equal={"attempt": attempt}),))
        if delay is None:
            self.store.transact((remove,))
            return
        target = due_key(self.issuer, self.clock.now() + delay, attempt)
        updated = replace(row, key=target, attributes={**row.attributes, "failures": failures})
        self.store.transact((remove, StatePut(updated, (ABSENT,))))


def _binding(row: StateItem, issuer: str) -> tuple[DeliveryNotice, int]:
    match row.attributes:
        case {
            "document": str(document),
            "revision": int(revision),
            "intent": str(intent),
            "attempt": str(attempt),
            "queued": str(queued),
            "request": str(request),
            "started": int(started),
            "duplicate": bool(duplicate),
        } if (
            row.key.partition_key == partition(issuer)
            and row.key.sort_key.endswith(f"#{attempt}")
            and all(
                value and "/" not in value for value in (document, intent, attempt, queued, request)
            )
        ):
            progress = DocumentProgress(AdmissionTarget(issuer, PRODUCTION), document, revision)
            return DeliveryNotice(
                progress,
                request,
                intent,
                None,
                (),
                False,
                retry_attempt_id=queued if queued != intent else None,
                confirmed_rejection=not duplicate,
                resumed_attempt_id=attempt if attempt != queued else None,
            ), started
    raise ValueError("Malformed Brevo tracking reference")
