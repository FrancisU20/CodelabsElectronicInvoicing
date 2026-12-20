import json
from dataclasses import replace
from datetime import timedelta
from unittest.mock import DEFAULT, Mock

import httpx
import pytest

from invoicing.adapters.email.brevo_email_sender import BrevoEmailSender
from invoicing.adapters.email.email_event_handler import EmailEventHandler
from invoicing.adapters.email.ses_email_sender import SesEmailSender
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal, delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_source import DeliverySource
from invoicing.application.delivery.email_ingress import EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.delivery.ride_archive import RideArchive
from invoicing.application.delivery.suppression_barrier_reconciler import (
    SuppressionBarrierReconciler,
)
from invoicing.application.delivery.suppression_replay import SuppressionReplay
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.document_effects import enqueue_turn
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import DUE_TIME, epoch_ms
from invoicing.application.outbox.outbox_effect import OutboxEffect
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.security.client_access import ClientAccess
from invoicing.application.security.download_urls import DownloadUrls
from invoicing.domain.invoice.delivery_recipient import delivery_recipient
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.m2m_handler import M2mHandler
from invoicing.ports.objects.object_ref import ObjectRef
from invoicing.ports.objects.stored_object import StoredObject
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateOperation
from invoicing.ports.write_conflict import WriteConflict
from tests.acceptance.test_delivery_safety import (
    ATTEMPT,
    ENVIRONMENT,
    EVENT,
    ISSUER,
    RECIPIENT,
    START,
    _event,
)
from tests.acceptance.test_invoice_admission import BODY, SCOPE, _client, _journal_root
from tests.fakes.delivery_setup import fiscal_artifacts as _fiscal_artifacts
from tests.fakes.delivery_setup import source as _source
from tests.fakes.delivery_setup import worker as _worker
from tests.fakes.mail_controls import cipher as _cipher
from tests.fakes.mail_controls import control as _control
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

TARGET = AdmissionTarget(ISSUER, ENVIRONMENT)
PROGRESS = DocumentProgress(TARGET, "fixture-doc", 1)
HEADER = document_header_key(PROGRESS.identifier)
NOTICE = DeliveryNotice(PROGRESS, "initial-rev1", ATTEMPT, RECIPIENT, (), False)
REQUEST = EmailSendRequest(ATTEMPT, RECIPIENT, ())
BREVO_BREAKER = StateKey("EMAIL_PROVIDER#BREVO", "BREAKER")
SES_BREAKER = StateKey("EMAIL_PROVIDER#SES", "BREAKER")
WAITING = StateRange(f"DEFERRED_EMAIL#{ENVIRONMENT}#{ISSUER}", "WAIT#", "WAIT#~")
TOPIC = "fixture-topic"
SECRET = b"fixture"


class GuardRig:
    def __init__(self) -> None:
        self.state = MemoryStateStore()
        self.objects = MemoryObjectStore()
        self.clock = MemoryClock(START)
        self.observer = RecordingTransitionObserver()
        cipher = _cipher()
        self.journal = DeliveryJournal(self.objects, cipher)
        self.index = DeliveryAttemptIndex(self.state, cipher, self.observer)
        self.suppressions = SuppressionStore(self.state, cipher)
        self.control = _control()
        self.factories = {provider: Mock() for provider in EmailProvider}
        sender = self.factories[EmailProvider.SES].return_value
        sender.send.return_value = EmailSendResult(EmailSendStatus.ACCEPTED, "fixture")
        brevo = self.factories[EmailProvider.BREVO].return_value
        brevo.send.return_value = EmailSendResult(EmailSendStatus.ACCEPTED, "brevo-fixture")
        self.guard = GuardedEmailSender(
            self.state,
            self.control,
            self.suppressions,
            self.factories,
            dev=False,
            allowlist={ISSUER: frozenset({RECIPIENT})},
            environment=ENVIRONMENT,
            clock=self.clock,
        )
        self.replay = SuppressionReplay(ENVIRONMENT, self.objects, self.suppressions)

    @property
    def sender(self) -> Mock:
        sender: Mock = self.factories[EmailProvider.SES].return_value
        return sender

    def processor(self, after: timedelta | None = None) -> DeliverNotice:
        return DeliverNotice(
            self.journal,
            self.guard,
            self.clock,
            self.observer,
            store=self.state,
            attempts=self.index,
            reconcile_after=after,
        )

    def uncertain(self) -> DeliverNotice:
        self.sender.send.return_value = EmailSendResult(EmailSendStatus.UNCERTAIN)
        processor = self.processor(timedelta(minutes=2))
        self.state.transact(processor.prepare(NOTICE).operations)
        return processor

    def ingress(self) -> EmailIngress:
        return EmailIngress(
            ENVIRONMENT,
            self.control,
            self.objects,
            self.suppressions,
            MemoryFaultInjector(),
            attempts=self.index,
            clock=self.clock,
        )

    def events(self) -> EmailEventHandler:
        return EmailEventHandler(
            self.ingress(),
            self.index,
            ENVIRONMENT,
            ses_topic=TOPIC,
            brevo_secret=SECRET,
            dev=False,
        )

    def fiscal_header(self, **metadata: str | int) -> None:
        self.state.transact(
            (
                StatePut(
                    StateItem(
                        HEADER,
                        {
                            "issuerId": ISSUER,
                            "fiscalEnvironment": ENVIRONMENT,
                            "revision": 1,
                            "fiscalStatus": FiscalStatus.SIGNED,
                            "admissionKey": "fixture-admission",
                            **metadata,
                        },
                    )
                ),
            )
        )

    def credits(self, remaining: int) -> None:
        self.state.transact((StatePut(StateItem(BREVO_CREDITS, {"remaining": remaining})),))

    def barrier(self, event_id: str = EVENT, *, key: str = "fixture") -> StateKey:
        identity = self.suppressions.fingerprint(RECIPIENT)
        self.suppressions.put_barrier(identity, event_id, key, START, environment=ENVIRONMENT)
        return StateKey(f"SUPPRESSION#{identity}", "SCOPE#GLOBAL")


@pytest.fixture
def guard_rig() -> GuardRig:
    return GuardRig()


@pytest.mark.arch("§10.5")
def test_existing_attempt_marker_prevents_a_second_send(guard_rig: GuardRig) -> None:
    rig = guard_rig
    sender = rig.sender

    def already_claimed() -> Mock:
        assert rig.journal.attempted(NOTICE, EmailProvider.SES, START)
        return sender

    rig.factories[EmailProvider.SES].side_effect = already_claimed
    effect = rig.processor().prepare(NOTICE)
    assert effect.retry_at == epoch_ms(START + timedelta(seconds=90))
    sender.send.assert_not_called()


@pytest.mark.arch("§10.5")
def test_started_attempt_waits_its_lease_then_settles_uncertain_without_sending(
    guard_rig: GuardRig,
) -> None:
    rig = guard_rig
    rig.journal.attempted(NOTICE, EmailProvider.SES, START)
    rig.clock.advance(timedelta(seconds=30))
    processor = rig.processor()
    assert processor.prepare(NOTICE).retry_at == epoch_ms(START + timedelta(seconds=90))
    rig.clock.advance(timedelta(seconds=61))
    processor.prepare(NOTICE)
    assert rig.journal.recorded(NOTICE) == DeliveryStatus.UNCERTAIN
    rig.sender.send.assert_not_called()


@pytest.mark.arch("§10.1")
def test_possible_duplicate_waits_the_calibrated_window(guard_rig: GuardRig) -> None:
    rig = guard_rig
    processor = rig.uncertain()
    rig.clock.advance(timedelta(minutes=1))
    assert processor.prepare(NOTICE).retry_at == epoch_ms(START + timedelta(minutes=2))
    rig.sender.send.assert_called_once()


@pytest.mark.arch("§10.1")
@pytest.mark.parametrize("within_factory", [False, True])
def test_event_resolving_original_attempt_cancels_marked_retry(
    guard_rig: GuardRig, within_factory: bool
) -> None:
    rig = guard_rig
    processor = rig.uncertain()
    rig.clock.advance(timedelta(minutes=2))
    delivered = replace(_event(), status=DeliveryStatus.DELIVERED)
    sender = rig.sender

    def resolving() -> Mock:
        rig.index.apply(delivered)
        return sender

    if within_factory:
        rig.factories[EmailProvider.SES].side_effect = resolving
    else:
        rig.index.apply(delivered)
    processor.prepare(NOTICE)

    sender.send.assert_called_once()
    stored = rig.state.get_strong(delivery_key(NOTICE))
    assert stored is not None and stored.attributes["status"] == DeliveryStatus.DELIVERED


@pytest.mark.arch("§10.1")
def test_ses_sender_requires_sdk_retries_disabled(guard_rig: GuardRig) -> None:
    client = Mock()
    client.meta.config.retries = {"total_max_attempts": 3}
    with pytest.raises(ValueError, match="retries"):
        SesEmailSender(
            client,
            guard_rig.objects,
            "sender@example.test",
            configuration_set="fixture",
            environment=ENVIRONMENT,
        )


@pytest.mark.arch("§10.4")
@pytest.mark.parametrize(
    ("mode", "ses", "brevo", "result"),
    [
        (EmailControlMode.PAUSED_RESTORE, True, True, DeliveryStatus.DEFERRED_QUOTA),
        (EmailControlMode.OPEN, False, True, EmailProvider.BREVO),
        (EmailControlMode.OPEN, False, False, DeliveryStatus.DEFERRED_QUOTA),
    ],
)
def test_provider_selection_respects_restore_and_per_provider_enablement(
    guard_rig: GuardRig,
    mode: EmailControlMode,
    ses: bool,
    brevo: bool,
    result: EmailProvider | DeliveryStatus,
) -> None:
    rig = guard_rig
    rig.credits(3)
    rig.control.read_email_control.return_value = replace(
        rig.control.read_email_control.return_value,
        mode=mode,
        ses_enabled=ses,
        brevo_enabled=brevo,
    )
    assert rig.guard.select(ISSUER, RECIPIENT) == result


@pytest.mark.arch("§10.4")
@pytest.mark.parametrize("race", [False, True])
def test_applied_event_never_reopens_a_barrier(
    guard_rig: GuardRig, monkeypatch: pytest.MonkeyPatch, race: bool
) -> None:
    rig = guard_rig
    identity = rig.suppressions.fingerprint(RECIPIENT)
    key = rig.barrier()
    if race:
        original = rig.state.transact

        def apply_first(operations: tuple[StateOperation, ...]) -> None:
            monkeypatch.setattr(rig.state, "transact", original)
            original(
                (
                    StatePatch(
                        key, StateChanges(assign={"state": "PENDING_BARRIER", "eventId": EVENT})
                    ),
                )
            )
            rig.suppressions.apply(identity, EVENT)
            original(operations)

        rig.state.transact(
            (StatePatch(key, StateChanges(assign={"state": "ACTIVE", "eventId": ATTEMPT})),)
        )
        monkeypatch.setattr(rig.state, "transact", apply_first)
    else:
        rig.suppressions.apply(identity, EVENT)
    rig.barrier()
    stored = rig.state.get_strong(key)
    assert stored is not None and stored.attributes["state"] == "ACTIVE"
    assert DUE_TIME not in stored.attributes


@pytest.mark.arch("§10.4")
def test_second_barrier_cannot_replace_a_pending_one(guard_rig: GuardRig) -> None:
    rig = guard_rig
    key = rig.barrier()
    with pytest.raises(PreconditionFailed):
        rig.barrier(ATTEMPT)
    stored = rig.state.get_strong(key)
    assert stored is not None and stored.attributes["eventId"] == EVENT


@pytest.mark.arch("§10.4")
def test_apply_requires_the_pending_barrier_of_the_same_event(guard_rig: GuardRig) -> None:
    rig = guard_rig
    key = rig.barrier()
    with pytest.raises(PreconditionFailed):
        rig.suppressions.apply(rig.suppressions.fingerprint(RECIPIENT), ATTEMPT)
    stored = rig.state.get_strong(key)
    assert stored is not None and stored.attributes["state"] == "PENDING_BARRIER"


@pytest.mark.arch("§10.4")
@pytest.mark.parametrize("active", [False, True])
def test_reconciler_ignores_active_or_not_yet_due_barriers(
    guard_rig: GuardRig, active: bool
) -> None:
    rig = guard_rig
    rig.ingress().receive_bound(_event(), EmailProvider.SES, rig.index)
    fingerprint = rig.suppressions.fingerprint(RECIPIENT)
    key = StateKey(f"SUPPRESSION#{fingerprint}", "SCOPE#GLOBAL")
    state = "ACTIVE" if active else "PENDING_BARRIER"
    rig.state.transact(
        (
            StatePatch(
                key,
                StateChanges(
                    assign={
                        "state": state,
                        DUE_TIME: epoch_ms(START + timedelta(minutes=2)),
                    }
                ),
            ),
        )
    )
    rig.clock.advance(timedelta(minutes=3 if active else 1))
    before = rig.state.get_strong(key)
    reconciler = SuppressionBarrierReconciler(
        rig.state,
        rig.objects,
        rig.replay,
        clock=rig.clock,
        observer=rig.observer,
    )

    assert not reconciler.reconcile(key)
    assert rig.state.get_strong(key) == before


@pytest.mark.arch("§10.4")
@pytest.mark.parametrize("wrong_environment", [True, False])
def test_replay_rejects_evidence_of_another_environment_or_key(
    guard_rig: GuardRig, wrong_environment: bool
) -> None:
    rig = guard_rig
    rig.objects.put_if_absent(
        f"suppressions/gen-2/{EVENT}.json",
        json.dumps(
            {
                "environment": FiscalEnvironment.PRODUCTION if wrong_environment else ENVIRONMENT,
                "recipientHmac": rig.suppressions.fingerprint(RECIPIENT),
                "eventId": EVENT if wrong_environment else ATTEMPT,
                "at": START.isoformat(),
            }
        ).encode(),
    )
    with pytest.raises(ValueError):
        rig.replay.page(2, limit=5)
    assert not rig.suppressions.blocked(ISSUER, RECIPIENT)


def _sns(
    *,
    topic: str = TOPIC,
    environment: FiscalEnvironment = ENVIRONMENT,
    kind: str = "Delivery",
    recipient: str = RECIPIENT,
) -> dict[str, object]:
    message = {
        "eventType": kind,
        "mail": {
            "destination": [recipient],
            "tags": {"deliveryAttemptId": [ATTEMPT], "environment": [environment]},
        },
        kind.lower(): {"timestamp": START.isoformat(), "bounceType": "Transient"},
    }
    return {
        "Records": [
            {
                "EventSource": "aws:sns",
                "Sns": {
                    "TopicArn": topic,
                    "MessageId": EVENT,
                    "Message": json.dumps(message),
                },
            }
        ]
    }


def _brevo(environment: FiscalEnvironment = ENVIRONMENT) -> dict[str, object]:
    return {
        "event": "spam",
        "email": RECIPIENT,
        "id": 2,
        "ts_event": int(START.timestamp()),
        "X-Mailin-custom": f"deliveryAttemptId:{ATTEMPT}|environment:{environment}",
    }


@pytest.mark.arch("§10.4")
def test_transient_ses_bounce_does_not_suppress(guard_rig: GuardRig) -> None:
    rig = guard_rig
    rig.index.register(NOTICE, EmailProvider.SES)
    rig.events().ses(_sns(kind="Bounce"))
    assert not rig.suppressions.blocked(ISSUER, RECIPIENT)
    assert rig.objects.list_prefix("suppressions/", limit=7).objects == ()


@pytest.mark.arch("§10.4")
def test_brevo_checks_suppression_again_after_loading_attachments(
    guard_rig: GuardRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = guard_rig
    rig.credits(3)
    rig.control.read_email_control.return_value = replace(
        rig.control.read_email_control.return_value,
        mode=EmailControlMode.FORCE_BREVO,
    )
    ref = rig.objects.put_if_absent("delivered/fixture.ride.pdf", b"fixture")
    original = rig.objects.get

    def load_attachment(key: str, *, version_id: str | None = None) -> StoredObject | None:
        rig.barrier()
        return original(key, version_id=version_id)

    transport = Mock(return_value=httpx.Response(201, json={"messageId": "fixture"}))
    monkeypatch.setattr(rig.objects, "get", load_attachment)
    rig.factories[EmailProvider.BREVO].return_value = BrevoEmailSender(
        rig.objects,
        "source@example.test",
        ENVIRONMENT,
        "fixture",
        transport=httpx.MockTransport(transport),
    )
    result = rig.guard.submit(ISSUER, EmailProvider.BREVO, replace(REQUEST, attachments=(ref,)))
    assert result == EmailSendResult(EmailSendStatus.SUPPRESSED)
    transport.assert_not_called()


@pytest.mark.arch("§10.6")
def test_ses_notification_from_another_topic_is_rejected(guard_rig: GuardRig) -> None:
    rig = guard_rig
    rig.index.register(NOTICE, EmailProvider.SES)
    with pytest.raises(ValueError):
        rig.events().ses(_sns(topic="some-other-topic"))
    assert not rig.suppressions.blocked(ISSUER, RECIPIENT)
    assert rig.objects.list_prefix("email-events/", limit=7).objects == ()


@pytest.mark.arch("§10.6")
@pytest.mark.parametrize("path", ["ses", "brevo", "bound"])
def test_handler_rejects_events_of_another_environment(guard_rig: GuardRig, path: str) -> None:
    rig = guard_rig
    other = FiscalEnvironment.PRODUCTION
    rig.index.register(NOTICE, EmailProvider.SES)
    rig.index.register(
        replace(NOTICE, progress=replace(PROGRESS, target=AdmissionTarget(ISSUER, other))),
        EmailProvider.SES,
    )
    with pytest.raises(ValueError):
        if path == "ses":
            rig.events().ses(_sns(environment=other))
        elif path == "brevo":
            rig.events().brevo(_brevo(environment=other), SECRET)
        else:
            rig.ingress().receive_bound(_event(other), EmailProvider.SES, rig.index)
    assert rig.objects.list_prefix("email-events/", limit=7).objects == ()
    assert rig.objects.list_prefix("suppressions/", limit=7).objects == ()


@pytest.mark.arch("§10.6")
@pytest.mark.parametrize("wrong_provider", [True, False])
def test_event_must_match_its_attempt_provider_and_recipient(
    guard_rig: GuardRig, wrong_provider: bool
) -> None:
    rig = guard_rig
    rig.state.transact(rig.processor().prepare(NOTICE).operations)
    with pytest.raises(ValueError):
        if wrong_provider:
            rig.events().brevo(_brevo(), SECRET)
        else:
            rig.events().ses(_sns(recipient="other@example.test"))
    stored = rig.state.get_strong(delivery_key(NOTICE))
    assert stored is not None and stored.attributes["status"] == DeliveryStatus.SENT


def _intent(progress: DocumentProgress, operation: DeliveryOperation) -> OutboxIntent:
    row = enqueue_turn(progress, START, operation=operation).state_item
    intent = OutboxIntent.read(row, progress.target.environment)
    assert intent is not None
    return intent


@pytest.mark.arch("§10.5")
def test_ride_generation_failure_sends_once_after_retry(guard_rig: GuardRig) -> None:
    _fiscal_artifacts(guard_rig)
    operation = DeliveryOperation.INITIAL
    intent = enqueue_turn(PROGRESS, START, operation=operation).state_item
    published = replace(intent, attributes={**intent.attributes, "state": IntentStatus.PUBLISHED})
    guard_rig.state.transact((StatePut(published),))
    renderer = Mock()
    renderer.render.return_value = b"fixture-pdf"
    generator = Mock(wraps=RideArchive(guard_rig.objects, renderer))
    generator.generate.side_effect = (ValueError("fixture RIDE generation failure"), DEFAULT)
    admission = Mock()
    admission.payload.return_value = {"deliveryEmail": RECIPIENT}
    source = DeliverySource(guard_rig.state, guard_rig.objects, admission, generator)
    worker = _worker(guard_rig, source)
    journal_notice = replace(NOTICE, intent_id=str(intent.attributes["intentId"]))

    with pytest.raises(ValueError, match="fixture RIDE generation failure"):
        worker.process(intent.key, ENVIRONMENT, PROGRESS.revision, operation)
    guard_rig.sender.send.assert_not_called()
    assert guard_rig.journal.started_at(journal_notice) is None

    assert worker.process(intent.key, ENVIRONMENT, PROGRESS.revision, operation) == (
        OutboxEffectOutcome.APPLIED
    )
    guard_rig.sender.send.assert_called_once()

    assert worker.process(intent.key, ENVIRONMENT, PROGRESS.revision, operation) == (
        OutboxEffectOutcome.ALREADY_DONE
    )
    guard_rig.sender.send.assert_called_once()


@pytest.mark.arch("§10.5")
def test_authorized_notice_waits_for_initial_outcome(guard_rig: GuardRig) -> None:
    rig = guard_rig
    rig.fiscal_header()
    rig.journal.request(NOTICE)
    operation = DeliveryOperation.AUTHORIZED
    effect = _worker(rig, _source(rig))._prepare(
        _intent(PROGRESS, operation), ENVIRONMENT, operation
    )
    assert effect.retry_at == epoch_ms(START + timedelta(seconds=30))
    rig.sender.send.assert_not_called()


@pytest.mark.arch("§10.5")
def test_authorized_notice_is_skipped_when_initial_used_authorized_evidence(
    guard_rig: GuardRig,
) -> None:
    rig = guard_rig
    _fiscal_artifacts(rig)
    initial = replace(NOTICE, authorized=True, attachments=(ObjectRef("fixture.pdf", "fixture"),))
    rig.state.transact(rig.processor().prepare(initial).operations)
    operation = DeliveryOperation.AUTHORIZED
    effect = _worker(rig, _source(rig))._prepare(
        _intent(PROGRESS, operation), ENVIRONMENT, operation
    )

    assert effect == OutboxEffect()
    rig.sender.send.assert_called_once()


@pytest.mark.arch("§10.5")
@pytest.mark.parametrize("stale", [False, True])
def test_sent_or_stale_deferred_notice_leaves_the_queue(guard_rig: GuardRig, stale: bool) -> None:
    rig = guard_rig
    rig.control.read_email_control.return_value = replace(
        rig.control.read_email_control.return_value,
        mode=EmailControlMode.PAUSED_RESTORE,
    )
    rig.fiscal_header()
    processor = rig.processor()
    operation = DeliveryOperation.INITIAL
    intent = _intent(PROGRESS, operation)
    notice = replace(NOTICE, intent_id=intent.message.intent_id)
    rig.state.transact(processor.prepare(notice).operations)
    assert rig.state.query_strong(WAITING, limit=5).items
    rig.control.read_email_control.return_value = _control().read_email_control.return_value
    if stale:
        rig.fiscal_header(revision=2)
        effect = _worker(rig, _source(rig))._prepare(intent, ENVIRONMENT, operation)
    else:
        effect = processor.prepare(notice)
    rig.state.transact(effect.operations)
    assert not rig.state.query_strong(WAITING, limit=5).items
    second = replace(
        NOTICE,
        intent_id=EVENT,
        progress=replace(PROGRESS, identifier="later-fixture-doc"),
    )
    rig.state.transact(processor.prepare(second).operations)
    assert rig.journal.recorded(second) == DeliveryStatus.SENT
    assert rig.sender.send.call_count == (1 if stale else 2)


@pytest.mark.arch("§10.5")
def test_journal_bound_to_another_intent_is_not_sent(guard_rig: GuardRig) -> None:
    rig = guard_rig
    rig.fiscal_header()
    foreign = replace(NOTICE, attachments=(ObjectRef("fixture.pdf", "fixture"),))
    rig.journal.request(foreign)
    rig.journal.attempted(foreign, EmailProvider.SES, START)
    operation = DeliveryOperation.INITIAL

    effect = _worker(rig, _source(rig))._prepare(
        _intent(PROGRESS, operation), ENVIRONMENT, operation
    )

    assert effect == OutboxEffect()
    rig.sender.send.assert_not_called()


@pytest.mark.arch("§10.5")
@pytest.mark.parametrize("metadata", [{"issuerId": "other"}, {"revision": 2}])
def test_delivery_ignores_header_of_another_issuer_or_revision(
    guard_rig: GuardRig, metadata: dict[str, str | int]
) -> None:
    rig = guard_rig
    rig.fiscal_header(**metadata)
    assert _source(rig).header(PROGRESS) is None
    assert rig.objects.list_prefix("delivered/", limit=7).objects == ()


@pytest.mark.arch("§10.5")
def test_authorized_evidence_digest_mismatch_blocks_delivery(guard_rig: GuardRig) -> None:
    rig = guard_rig
    _fiscal_artifacts(rig, digest="fixture-wrong-digest")
    with pytest.raises(ValueError, match="digest"):
        _source(rig).load(PROGRESS, NOTICE.request_id, ATTEMPT, authorized=True)
    assert rig.objects.list_prefix("delivered/", limit=7).objects == ()


@pytest.mark.arch("§10.5")
def test_authorized_document_uses_authorized_variant_with_or_without_recipient(
    guard_rig: GuardRig,
) -> None:
    rig = guard_rig
    authorized = _fiscal_artifacts(rig)
    notice = _source(rig).load(PROGRESS, NOTICE.request_id, ATTEMPT, authorized=True)
    assert notice is not None and notice.authorized
    assert notice.attachments[0] == authorized
    assert notice.attachments[1].key.endswith("rev-1.authorized.ride.pdf")
    physical = _source(rig, recipient=None).load(
        PROGRESS, NOTICE.request_id, ATTEMPT, authorized=True
    )
    assert physical is not None and physical.recipient is None
    assert physical.attachments == notice.attachments


@pytest.mark.arch("§10.1")
def test_uncertain_ses_opens_circuit_and_diverts_new_sends_to_brevo(guard_rig: GuardRig) -> None:
    rig = guard_rig
    rig.credits(3)
    rig.sender.send.return_value = EmailSendResult(EmailSendStatus.UNCERTAIN)
    assert rig.guard.submit(ISSUER, EmailProvider.SES, REQUEST) == EmailSendResult(
        EmailSendStatus.UNCERTAIN
    )
    assert rig.guard.select(ISSUER, RECIPIENT) == EmailProvider.BREVO
    rig.state.transact(
        (
            StatePut(
                StateItem(
                    BREVO_BREAKER,
                    {
                        "openUntil": epoch_ms(START + timedelta(seconds=30)),
                    },
                )
            ),
        )
    )
    assert rig.guard.select(ISSUER, RECIPIENT) == DeliveryStatus.DEFERRED_QUOTA
    rig.clock.advance(timedelta(seconds=30))
    assert rig.guard.select(ISSUER, RECIPIENT) == EmailProvider.SES


@pytest.mark.arch("§10.1")
def test_provider_changed_between_selection_and_submit_is_not_used(guard_rig: GuardRig) -> None:
    rig = guard_rig
    rig.credits(3)
    provider = rig.guard.select(ISSUER, RECIPIENT)
    assert provider is EmailProvider.SES
    rig.state.transact(
        (
            StatePut(
                StateItem(
                    SES_BREAKER,
                    {
                        "openUntil": epoch_ms(START + timedelta(seconds=30)),
                    },
                )
            ),
        )
    )
    assert rig.guard.submit(ISSUER, provider, REQUEST) == DeliveryStatus.DEFERRED_QUOTA
    assert all(factory.call_count == 0 for factory in rig.factories.values())


@pytest.mark.arch("§10.2")
def test_brevo_credit_is_reserved_once_per_attempt_and_conditionally(
    guard_rig: GuardRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = guard_rig
    rig.credits(4)
    rig.control.read_email_control.return_value = _control(
        brevo=True
    ).read_email_control.return_value
    assert isinstance(rig.guard.submit(ISSUER, EmailProvider.BREVO, REQUEST), EmailSendResult)
    assert isinstance(rig.guard.submit(ISSUER, EmailProvider.BREVO, REQUEST), EmailSendResult)
    stored = rig.state.get_strong(BREVO_CREDITS)
    assert stored is not None and stored.attributes["remaining"] == 3
    original = rig.state.transact

    def race(operations: tuple[StateOperation, ...]) -> None:
        original((StatePatch(BREVO_CREDITS, StateChanges(assign={"remaining": 1})),))
        original(operations)

    monkeypatch.setattr(rig.state, "transact", race)
    assert (
        rig.guard.submit(ISSUER, EmailProvider.BREVO, replace(REQUEST, delivery_attempt_id=EVENT))
        == DeliveryStatus.DEFERRED_QUOTA
    )
    stored = rig.state.get_strong(BREVO_CREDITS)
    assert stored is not None and stored.attributes["remaining"] == 1


@pytest.mark.arch("§10.2")
def test_deferral_fails_when_fiscal_state_changes_concurrently(guard_rig: GuardRig) -> None:
    rig = guard_rig
    rig.fiscal_header()
    rig.control.read_email_control.return_value = _control(
        brevo=True
    ).read_email_control.return_value
    effect = rig.processor().prepare(NOTICE)
    rig.fiscal_header(fiscalStatus=FiscalStatus.AUTHORIZED)

    with pytest.raises(PreconditionFailed):
        rig.state.transact(effect.operations)


@pytest.mark.arch("§10.5")
@pytest.mark.parametrize("issue", ["issuer", "hmac", "request-intent", "result-attempt"])
def test_delivery_journal_rejects_foreign_or_tampered_evidence(
    guard_rig: GuardRig, issue: str
) -> None:
    rig = guard_rig
    rig.journal.request(NOTICE)
    if issue == "issuer":
        different = replace(PROGRESS, target=AdmissionTarget("other-issuer", ENVIRONMENT))
        with pytest.raises(ValueError):
            rig.journal.restore(different, NOTICE.request_id)
        return
    if issue == "request-intent":
        with pytest.raises(ValueError):
            rig.journal.request(replace(NOTICE, intent_id=EVENT))
        return
    if issue == "hmac":
        path = f"{NOTICE.prefix}/request.json"
        original = rig.objects.get(path)
        assert original is not None
        row = json.loads(original.content)
        row["recipientHmac"] = "different"
        spoofed = MemoryObjectStore()
        spoofed.put_if_absent(path, json.dumps(row).encode())
        with pytest.raises(ValueError):
            DeliveryJournal(spoofed, _cipher()).restore(PROGRESS, NOTICE.request_id)
        return
    rig.objects.put_if_absent(
        f"{NOTICE.prefix}/{ATTEMPT}.result.json",
        json.dumps({"status": DeliveryStatus.SENT, "deliveryAttemptId": EVENT}).encode(),
    )
    with pytest.raises(ValueError):
        rig.journal.recorded(NOTICE)


@pytest.mark.arch("§10.6")
@pytest.mark.parametrize("already_deferred", [False, True])
def test_event_before_outcome_commit_is_retried(
    guard_rig: GuardRig, already_deferred: bool
) -> None:
    rig = guard_rig
    rig.index.register(NOTICE, EmailProvider.SES)
    if already_deferred:
        rig.state.transact(
            (
                StatePut(
                    StateItem(
                        delivery_key(NOTICE),
                        {
                            "status": DeliveryStatus.DEFERRED_QUOTA,
                        },
                    )
                ),
            )
        )
    with pytest.raises(WriteConflict):
        rig.index.apply(replace(_event(), status=DeliveryStatus.DELIVERED))


@pytest.mark.arch("§10.5")
def test_ride_with_altered_digest_tag_is_rejected(guard_rig: GuardRig) -> None:
    rig = guard_rig
    _fiscal_artifacts(rig)
    source = _source(rig)
    notice = source.load(PROGRESS, NOTICE.request_id, ATTEMPT, authorized=True)
    assert notice is not None
    rig.objects.set_tags(notice.attachments[1], {"sha256": "different"})
    with pytest.raises((PreconditionFailed, ValueError)):
        source.load(PROGRESS, NOTICE.request_id, ATTEMPT, authorized=True)


@pytest.mark.arch("§4.1")
@pytest.mark.parametrize("address", ["a@", " a@b.ec"])
def test_admission_rejects_malformed_delivery_email(guard_rig: GuardRig, address: str) -> None:
    rig = guard_rig
    payload = {**json.loads(BODY), "deliveryEmail": address}
    handler = _client(rig.objects, rig.state, MemoryFaultInjector(), rig.clock)
    reply = handler.handle(
        SCOPE,
        HttpRequest(
            "POST",
            f"/v1/issuers/{SCOPE.issuer_id}/invoices",
            {"Idempotency-Key": "fixture-invalid-delivery"},
            json.dumps(payload),
        ),
    )

    assert reply.status_code == 400
    with pytest.raises(ValueError, match="Invalid delivery address"):
        delivery_recipient({"deliveryEmail": address})
    assert rig.objects.get(f"{_journal_root('fixture-invalid-delivery')}/decision.json") is None


@pytest.mark.arch("§10.1")
@pytest.mark.parametrize("throttled", [False, True])
def test_confirmed_rejection_only_retries_throttling_with_one_unmarked_attempt(
    guard_rig: GuardRig,
    throttled: bool,
) -> None:
    rig = guard_rig
    rejected = EmailSendStatus.THROTTLED if throttled else EmailSendStatus.REJECTED
    rig.sender.send.side_effect = (EmailSendResult(rejected), EmailSendResult(rejected))
    processor = rig.processor()

    first = processor.prepare(NOTICE)
    rig.state.transact(first.operations)
    assert rig.journal.recorded(NOTICE) == DeliveryStatus.REJECTED
    assert first.retry_at == (epoch_ms(START + timedelta(seconds=30)) if throttled else None)
    rig.clock.advance(timedelta(seconds=29))
    assert processor.prepare(NOTICE).retry_at == first.retry_at
    rig.sender.send.assert_called_once()
    rig.clock.advance(timedelta(seconds=1))

    final = processor.prepare(NOTICE)
    assert final.retry_at is None
    if final.operations:
        rig.state.transact(final.operations)
    assert not processor.prepare(NOTICE).operations
    if throttled:
        first_call, second_call = rig.sender.send.call_args_list
        assert first_call.args[0].delivery_attempt_id == ATTEMPT
        successor = second_call.args[0].delivery_attempt_id
        assert successor != ATTEMPT
        marker = rig.objects.get(f"{NOTICE.prefix}/{successor}.attempt.json")
        assert marker is not None and json.loads(marker.content)["possibleDuplicate"] is False
        result = rig.objects.get(f"{NOTICE.prefix}/{successor}.result.json")
        assert (
            result is not None and json.loads(result.content)["status"] == DeliveryStatus.REJECTED
        )
    else:
        rig.sender.send.assert_called_once()


@pytest.mark.arch("§10.1")
@pytest.mark.arch("§10.2")
def test_deferred_successor_of_a_throttled_attempt_resumes_after_recharge() -> None:
    rig = GuardRig()
    rig.fiscal_header()
    rig.sender.send.return_value = EmailSendResult(EmailSendStatus.THROTTLED)
    processor = rig.processor()
    rig.state.transact(processor.prepare(NOTICE).operations)
    rig.clock.advance(timedelta(seconds=30))
    rig.control.read_email_control.return_value = _control(
        brevo=True
    ).read_email_control.return_value
    rig.state.transact(processor.prepare(NOTICE).operations)
    assert rig.state.query_strong(WAITING, limit=2).items

    rig.credits(1)
    rig.clock.advance(timedelta(minutes=5))
    rig.state.transact(processor.prepare(NOTICE).operations)

    rig.factories[EmailProvider.BREVO].return_value.send.assert_called_once()
    assert not rig.state.query_strong(WAITING, limit=2).items


@pytest.mark.arch("§10.6")
def test_brevo_event_of_another_environment_is_rejected_even_with_matching_attempt() -> None:
    rig = GuardRig()
    other = FiscalEnvironment.PRODUCTION
    rig.index.register(NOTICE, EmailProvider.BREVO)
    rig.index.register(
        replace(
            NOTICE,
            progress=replace(
                PROGRESS, target=AdmissionTarget(NOTICE.progress.target.issuer_id, other)
            ),
        ),
        EmailProvider.BREVO,
    )
    with pytest.raises(ValueError):
        rig.events().brevo(_brevo(environment=other), SECRET)
    assert rig.objects.list_prefix("suppressions/", limit=7).objects == ()


@pytest.mark.arch("§10.6")
def test_concurrent_event_cannot_overwrite_a_newer_delivery_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rig = GuardRig()
    rig.state.transact(rig.processor().prepare(NOTICE).operations)
    original = rig.state.transact

    def race(operations: tuple[StateOperation, ...]) -> None:
        original(
            (
                StatePatch(
                    delivery_key(NOTICE),
                    StateChanges(assign={"status": DeliveryStatus.COMPLAINED}),
                ),
            )
        )
        original(operations)

    monkeypatch.setattr(rig.state, "transact", race)
    with pytest.raises(PreconditionFailed):
        rig.index.apply(replace(_event(), status=DeliveryStatus.DELIVERED))
    stored = rig.state.get_strong(delivery_key(NOTICE))
    assert stored is not None and stored.attributes["status"] == DeliveryStatus.COMPLAINED


@pytest.mark.arch("§10.6")
def test_authorized_ride_archived_without_recipient(guard_rig: GuardRig) -> None:
    rig = guard_rig
    initial = replace(NOTICE, recipient=None)
    rig.state.transact(rig.processor().prepare(initial).operations)
    _fiscal_artifacts(rig)
    operation = DeliveryOperation.AUTHORIZED
    worker = _worker(rig, _source(rig, recipient=None))
    assert worker._prepare(_intent(PROGRESS, operation), ENVIRONMENT, operation) == OutboxEffect()
    key = f"delivered/{ENVIRONMENT}/{ISSUER}/{PROGRESS.identifier}/rev-1.authorized.ride.pdf"
    artifact = rig.objects.get(key)
    assert artifact is not None
    rig.sender.send.assert_not_called()

    signer = Mock()
    signer.sign.return_value = "https://fixture.invalid/ride"
    downloads = DownloadUrls(rig.state, rig.objects, signer, rig.clock, observer=rig.observer)
    client = "erp-fixture"
    partition = f"CLIENT#{client}"
    rig.state.transact(
        (
            StatePut(StateItem(StateKey(partition, "PROFILE"), {})),
            StatePut(StateItem(StateKey(partition, f"ISSUER#{ISSUER}#{ENVIRONMENT}"), {})),
        )
    )
    handler = M2mHandler(
        ClientAccess(rig.state, rig.clock),
        ENVIRONMENT,
        invoice=Mock(),
        feed=Mock(),
        gaps=Mock(),
        downloads=downloads,
    )
    issued = int(START.timestamp())
    answer = handler.handle(
        {
            "version": "2.0",
            "rawPath": f"/v1/documents/{PROGRESS.identifier}/download-urls",
            "body": '{"variant":"ride"}',
            "requestContext": {
                "http": {"method": "POST"},
                "authorizer": {
                    "jwt": {
                        "claims": {
                            "client_id": client,
                            "token_use": "access",
                            "scope": "invoicing/documents.read",
                            "iat": str(issued),
                            "exp": str(issued + 14400),
                        }
                    }
                },
            },
        }
    )
    assert answer.status_code == 200
    assert json.loads(answer.body) == {"url": "https://fixture.invalid/ride"}
    signer.sign.assert_called_once_with(artifact.reference, 300)


@pytest.mark.arch("§1.1 §10.1")
def test_celcer_ses_closure_defers_only_the_allowed_pair(guard_rig: GuardRig) -> None:
    guard_rig.credits(3)
    sender = GuardedEmailSender(
        guard_rig.state,
        guard_rig.control,
        guard_rig.suppressions,
        {EmailProvider.SES: guard_rig.factories[EmailProvider.SES]},
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=FiscalEnvironment.CERTIFICATION,
        clock=guard_rig.clock,
    )
    assert sender.select(ISSUER, RECIPIENT) == EmailProvider.SES
    guard_rig.control.read_email_control.return_value = replace(
        guard_rig.control.read_email_control.return_value, ses_enabled=False
    )
    assert sender.select(ISSUER, RECIPIENT) == DeliveryStatus.DEFERRED_QUOTA
    assert sender.select("another", RECIPIENT) == DeliveryStatus.PHYSICAL_DELIVERY
    assert sender.select(ISSUER, "other@example.invalid") == DeliveryStatus.PHYSICAL_DELIVERY


@pytest.mark.arch("§9 §10.4")
def test_ses_only_ingress_rejects_webhook_and_foreign_topic(guard_rig: GuardRig) -> None:
    handler = EmailEventHandler(
        guard_rig.ingress(),
        guard_rig.index,
        FiscalEnvironment.CERTIFICATION,
        ses_topic=TOPIC,
        brevo_secret=None,
        dev=False,
    )
    with pytest.raises(ValueError, match="credential"):
        handler.brevo({}, b"")
    with pytest.raises(ValueError, match="source"):
        handler.ses(
            {
                "Records": [
                    {
                        "EventSource": "aws:sns",
                        "Sns": {"TopicArn": "foreign", "MessageId": "test", "Message": "{}"},
                    }
                ]
            }
        )


@pytest.mark.arch("§10.1 §10.4")
@pytest.mark.parametrize(
    ("credits", "expected"),
    [(0, DeliveryStatus.DEFERRED_QUOTA), (1, EmailProvider.BREVO)],
)
def test_missing_ses_sender_requires_an_available_fallback(
    guard_rig: GuardRig, credits: int, expected: EmailProvider | DeliveryStatus
) -> None:
    guard_rig.credits(credits)
    del guard_rig.factories[EmailProvider.SES]

    assert guard_rig.guard.select(ISSUER, RECIPIENT) == expected
