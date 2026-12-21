from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

import pytest

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.brevo_poll import FAILED, BrevoPoll
from invoicing.application.delivery.brevo_watch import PRODUCTION, watch
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal, delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.email_ingress import AFTER_SUPPRESSION_BARRIER, EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.mail_reputation import MailReputation
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.restore.mail_reopening import MailReopening
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.ports.services.ingress_mode import IngressMode
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_delivery_safety import ATTEMPT, ISSUER, RECIPIENT, START
from tests.fakes.mail_controls import cipher, control
from tests.fakes.memory_brevo_report import MemoryBrevoReport
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

pytestmark = pytest.mark.arch("§10.4")
MESSAGE = "<notice@example.invalid>"
NOTICE = DeliveryNotice(
    DocumentProgress(AdmissionTarget(ISSUER, PRODUCTION), "doc", 1),
    "initial",
    ATTEMPT,
    RECIPIENT,
    (),
    False,
)
BREVO = EmailProvider.BREVO
DELIVERED = (RECIPIENT, DeliveryStatus.DELIVERED, START)


class PollFixture:
    def __init__(self, *, interrupt: bool = False) -> None:
        self.store = MemoryStateStore()
        self.clock = MemoryClock(START)
        self.reports = MemoryBrevoReport()
        self.control = control()
        self.metric = Mock()
        faults = MemoryFaultInjector(
            frozenset({AFTER_SUPPRESSION_BARRIER}) if interrupt else frozenset()
        )
        self.objects = objects = MemoryObjectStore()
        matching = cipher()
        self.suppressions = SuppressionStore(self.store, matching)
        self.journal = DeliveryJournal(objects, matching)
        self.attempts = DeliveryAttemptIndex(self.store, matching, RecordingTransitionObserver())
        ingress = EmailIngress(
            PRODUCTION,
            self.control,
            objects,
            self.suppressions,
            faults,
            clock=self.clock,
            reputation=MailReputation(self.store, PRODUCTION, self.clock, self.metric, faults),
        )
        self.poll = BrevoPoll(
            issuer=ISSUER,
            store=self.store,
            attempts=self.attempts,
            journal=self.journal,
            reports=self.reports,
            control=self.control,
            clock=self.clock,
            ingress=ingress,
            metric=self.metric,
        )
        self.clock.advance(timedelta(minutes=1))

    def register(self, notice: DeliveryNotice = NOTICE, identity: str | None = MESSAGE) -> None:
        self.journal.request(notice)
        self.journal.attempted(notice, BREVO, START)
        self.attempts.register(notice, BREVO, started=START)
        status = DeliveryStatus.SENT if identity else DeliveryStatus.UNCERTAIN
        self.journal.result(notice, status, identity)
        self.store.transact((StatePut(StateItem(delivery_key(notice), {"status": status})),))

    def status(self, notice: DeliveryNotice = NOTICE) -> DeliveryStatus:
        ledger = self.store.get_strong(delivery_key(notice))
        assert ledger is not None
        status = ledger.attributes["status"]
        assert isinstance(status, str)
        return DeliveryStatus(status)


def test_restored_delivery_late_complaint_retries_after_barrier() -> None:
    setup = PollFixture(interrupt=True)
    setup.register()
    setup.store.transact(tuple(StateDelete(write.key) for write in watch(NOTICE, BREVO, START)))
    setup.attempts.register(NOTICE, BREVO, started=START)
    setup.reports.records[MESSAGE] = (DELIVERED,)
    setup.poll.run()
    assert setup.status() == DeliveryStatus.DELIVERED
    setup.attempts.register(NOTICE, BREVO, started=START)
    setup.clock.advance(timedelta(hours=7))
    setup.reports.records[MESSAGE] = (
        (RECIPIENT, DeliveryStatus.COMPLAINED, setup.clock.now()),
        DELIVERED,
    )
    with pytest.raises(InjectedFault):
        setup.poll.run()
    assert setup.suppressions.blocked(ISSUER, RECIPIENT)
    setup.poll.run()
    setup.clock.advance(timedelta(days=1))
    setup.poll.run()
    assert setup.status() == DeliveryStatus.COMPLAINED
    assert setup.reports.calls == [MESSAGE] * 3


def test_foreign_recipient_does_not_consume_other_attempt() -> None:
    setup = PollFixture()
    setup.register()
    other = replace(NOTICE, intent_id=ATTEMPT[:-1] + "1", request_id="next")
    setup.register(other, "second")
    setup.reports.records[MESSAGE] = (
        DELIVERED,
        ("web@example.invalid", DeliveryStatus.COMPLAINED, START),
    )
    setup.reports.records["second"] = ((RECIPIENT, DeliveryStatus.BOUNCED, START),)
    setup.poll.run()
    assert setup.status() == DeliveryStatus.SENT
    assert not setup.suppressions.blocked(ISSUER, "web@example.invalid")
    assert setup.status(other) == DeliveryStatus.BOUNCED and setup.suppressions.blocked(
        ISSUER, RECIPIENT
    )
    setup.metric.assert_any_call(FAILED)


def test_uncertain_attempt_cannot_query_without_identity() -> None:
    setup = PollFixture()
    setup.register(identity=None)
    setup.poll.run()
    assert setup.status() == DeliveryStatus.UNCERTAIN and not setup.reports.calls
    setup.metric.assert_any_call(FAILED)


def test_restore_pause_preserves_due_work() -> None:
    setup = PollFixture()
    setup.register()
    baseline = setup.control.read_email_control.return_value
    setup.control.read_email_control.return_value = replace(
        baseline, ingress_mode=IngressMode.S3_ONLY
    )
    setup.poll.run()
    assert not setup.reports.calls
    setup.control.read_email_control.return_value = baseline
    setup.reports.records[MESSAGE] = (DELIVERED,)
    setup.poll.run()
    assert setup.status() == DeliveryStatus.DELIVERED


def test_c2_requires_recovery_of_future_watch_before_allowing_ses() -> None:
    setup = PollFixture()
    setup.register()
    setup.reports.records[MESSAGE] = (DELIVERED,)
    setup.clock.advance(timedelta(hours=1))
    setup.poll.run()
    setup.clock.advance(timedelta(minutes=10))
    cut = Mock()
    cut.cipher = cipher()
    cut.target.ingress_generation = 2
    cut.recovery.run.environment = PRODUCTION
    cut.recovery.tables.state.return_value = setup.store
    cut.recovery.tables.inventory.return_value = tuple(
        (row.key, False) for row in setup.store.snapshot()
    )
    mail = MailReopening(cut, Mock(), RecordingTransitionObserver(), MemoryFaultInjector())
    with pytest.raises(ValueError, match="binding required"):
        mail.clean_pass(setup.objects, setup.control, setup.clock)
    setup.reports.records[MESSAGE] = (
        DELIVERED,
        (RECIPIENT, DeliveryStatus.COMPLAINED, setup.clock.now()),
    )
    ready = replace(mail, brevo=(ISSUER, setup.reports))
    assert ready.clean_pass(setup.objects, setup.control, setup.clock) == 1
    assert setup.status() == DeliveryStatus.COMPLAINED and setup.suppressions.blocked(
        ISSUER, RECIPIENT
    )
