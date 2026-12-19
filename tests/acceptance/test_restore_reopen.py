from dataclasses import replace
from datetime import datetime, timedelta
from json import loads
from unittest.mock import Mock, patch

import pytest

from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal, delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.email_ingress import AFTER_SUPPRESSION_PUT, EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.delivery.suppression_replay import SuppressionReplay
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.restore.mail_reopening import MailReopening
from invoicing.application.restore.provider_list import ProviderList
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.write_conflict import WriteConflict
from tests.acceptance.test_restore_ingress import COMPLAINT, IngressRig
from tests.acceptance.test_restore_orchestrator import POINT, RUN
from tests.acceptance.test_restore_table import TARGET
from tests.fakes.mail_controls import control
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

pytestmark = pytest.mark.arch("§7.4 §10.4 §10.5 §17 P-12")


def _changes(provider: EmailProvider, since: datetime) -> ProviderList:
    assert since == POINT - timedelta(hours=1)
    return ProviderList(provider, since, True, ())


@pytest.fixture
def restore() -> tuple[IngressRig, MailReopening]:
    rig = IngressRig()
    rig.switch()
    rig.clock.advance(timedelta(seconds=90))
    assert rig.worker().cutover(rig.cut) == 0
    return rig, MailReopening(
        rig.cut, _changes, RecordingTransitionObserver(), MemoryFaultInjector()
    )


def test_c2_repairs_an_interrupted_suppression_before_a_clean_pass(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    interrupted = EmailIngress(
        RUN.environment,
        rig.controls,
        rig.objects,
        rig.suppressions,
        MemoryFaultInjector(frozenset({AFTER_SUPPRESSION_PUT})),
        clock=rig.clock,
    )
    with pytest.raises(InjectedFault):
        interrupted.receive(COMPLAINT)
    fingerprint = rig.suppressions.fingerprint(COMPLAINT.recipient)
    assert not rig.suppressions.applied(fingerprint, COMPLAINT.event_id)
    with patch.object(
        SuppressionReplay, "scan", autospec=True, side_effect=SuppressionReplay.scan
    ) as scan:
        assert rig.worker().reopen(mail) == 1
        assert scan.call_args.kwargs["verify_only"]
    assert rig.suppressions.applied(fingerprint, COMPLAINT.event_id)
    evidence = rig.objects.get(RUN.prefix + "catch-up/c2.json")
    assert evidence and loads(evidence.content) == {"enumerated": 1, "applied": 1}
    rig.blocked(False)
    rig.blocked(True)


@pytest.mark.parametrize("provider", [EmailProvider.SES, EmailProvider.BREVO])
def test_barrier_after_c2_blocks_ready_worker_until_reconciled(
    restore: tuple[IngressRig, MailReopening], provider: EmailProvider
) -> None:
    rig, mail = restore
    guard, factory = _ready_worker(rig, provider)

    def changes(channel: EmailProvider, since: datetime) -> ProviderList:
        if channel == provider:
            assert rig.objects.get(RUN.prefix + "catch-up/c2.json")
            with (
                patch.object(rig.suppressions, "apply", side_effect=WriteConflict()),
                pytest.raises(WriteConflict),
            ):
                rig.ingress.receive(COMPLAINT)
        return _changes(channel, since)

    assert rig.worker().reopen(replace(mail, changes=changes)) == 0
    assert rig.controls.read_email_control().mode == EmailControlMode.OPEN
    fingerprint = rig.suppressions.fingerprint(COMPLAINT.recipient)
    assert not rig.suppressions.applied(fingerprint, COMPLAINT.event_id)
    request = EmailSendRequest(COMPLAINT.attempt_id, COMPLAINT.recipient, ())
    assert guard.submit(COMPLAINT.issuer_id, provider, request) == DeliveryStatus.SUPPRESSED
    factory.assert_not_called()
    assert SuppressionReplay(RUN.environment, rig.objects, rig.suppressions).scan((4,)).applied == 1
    assert rig.suppressions.applied(fingerprint, COMPLAINT.event_id)


def _ready_worker(rig: IngressRig, provider: EmailProvider) -> tuple[GuardedEmailSender, Mock]:
    state = rig.tables.restored
    state.transact((StatePut(StateItem(BREVO_CREDITS, {"remaining": 5})),))
    factory = Mock()
    guard = GuardedEmailSender(
        state,
        control(brevo=provider == EmailProvider.BREVO, generation=4),
        rig.suppressions,
        {provider: factory},
        dev=False,
        allowlist={COMPLAINT.issuer_id: frozenset({COMPLAINT.recipient})},
        environment=RUN.environment,
        clock=rig.clock,
    )
    assert guard.select(COMPLAINT.issuer_id, COMPLAINT.recipient) == provider
    return guard, factory


def test_provider_requires_its_complete_list_and_merges_global_suppressions(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore

    def changes(provider: EmailProvider, since: datetime) -> ProviderList:
        if provider == EmailProvider.BREVO:
            return replace(_changes(provider, since), complete=False)
        return replace(_changes(provider, since), blocked=((COMPLAINT.recipient, since),))

    with pytest.raises(ValueError, match="pending"):
        rig.worker().reopen(replace(mail, changes=changes))
    current = rig.controls.read_email_control()
    assert (
        current.mode == EmailControlMode.OPEN and current.ses_enabled and not current.brevo_enabled
    )
    assert not rig.objects.get(RUN.prefix + "catch-up/completed.json")
    rig.blocked(False)
    rig.blocked(True)
    assert rig.worker().reopen(mail) == 1
    assert rig.controls.read_email_control().brevo_enabled


@pytest.mark.parametrize(
    ("provider", "status"),
    [(EmailProvider.SES, DeliveryStatus.UNCERTAIN), (EmailProvider.BREVO, DeliveryStatus.SENT)],
)
def test_only_the_provider_with_an_unresolved_attempt_stays_paused(
    restore: tuple[IngressRig, MailReopening],
    provider: EmailProvider,
    status: DeliveryStatus,
) -> None:
    rig, mail = restore
    state = rig.tables.restored
    progress = DocumentProgress(TARGET, "document", 1)
    notice = DeliveryNotice(
        progress, "request", COMPLAINT.attempt_id, COMPLAINT.recipient, (), True
    )
    journal = DeliveryJournal(rig.objects, rig.cut.cipher)
    journal.request(notice)
    journal.attempted(notice, provider, rig.clock.now())
    attempts = DeliveryAttemptIndex(state, rig.cut.cipher, mail.observer)
    attempts.register(notice, provider, started=rig.clock.now())
    state.transact((StatePut(StateItem(delivery_key(notice), {"status": status})),))
    with pytest.raises(ValueError, match="pending"):
        rig.worker().reopen(mail)
    current = rig.controls.read_email_control()
    assert current.ses_enabled == (provider != EmailProvider.SES)
    assert current.brevo_enabled == (provider != EmailProvider.BREVO)
    rig.ingress.receive(
        replace(COMPLAINT, status=DeliveryStatus.DELIVERED, occurred_at=rig.clock.now())
    )
    assert rig.worker().reopen(mail) == 0
    delivery = state.get_strong(delivery_key(notice))
    assert delivery and delivery.attributes["status"] == DeliveryStatus.DELIVERED
    assert rig.worker().reopen(mail) == 0
