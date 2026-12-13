from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from invoicing.adapters.email.email_event_handler import EmailEventHandler
from invoicing.adapters.email.ses_email_sender import SesEmailSender
from invoicing.adapters.email.ssm_email_control import SsmEmailControl
from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS
from invoicing.application.delivery.defer_reason import DeferReason
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal, delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_source import DeliverySource
from invoicing.application.delivery.delivery_worker import DeliveryWorker
from invoicing.application.delivery.email_event import EmailEvent
from invoicing.application.delivery.email_ingress import (
    AFTER_SUPPRESSION_BARRIER,
    AFTER_SUPPRESSION_PUT,
    EmailIngress,
)
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.delivery.recipient_cipher import RecipientCipher
from invoicing.application.delivery.ride_archive import RideArchive
from invoicing.application.delivery.suppression_barrier_reconciler import (
    SuppressionBarrierReconciler,
)
from invoicing.application.delivery.suppression_replay import SuppressionReplay
from invoicing.application.delivery.suppression_store import PENDING_BARRIER, SuppressionStore
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.due_index import DUE_TIME, epoch_ms
from invoicing.application.feed.change_feed import ChangeFeed
from invoicing.application.feed.feed_event_type import FeedEventType
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.domain.invoice.delivery_recipient import delivery_recipient
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.objects.stored_object import StoredObject
from invoicing.ports.services.email_control import EmailControl
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.ingress_mode import IngressMode
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_sign_invoice import SigningTestRig, _generate_identity
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_queue import MemoryQueue
from tests.fakes.memory_recipient_encryption import MemoryRecipientEncryption
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver
from tests.integration.acceptance_stores import AcceptanceStores

START = datetime(2026, 12, 10, tzinfo=UTC)
ENVIRONMENT = FiscalEnvironment.CERTIFICATION
ISSUER = "fixture-issuer"
RECIPIENT = "synthetic@example.test"
ATTEMPT = "01KC59R8000000000000000000"
EVENT = "01KC59R8000000000000000001"


def _cipher() -> RecipientCipher:
    return RecipientCipher(MemoryRecipientEncryption(bytes(range(32))), bytes(reversed(range(32))))


def _control(*, brevo: bool = False, generation: int = 2) -> Mock:
    control = Mock()
    control.read_email_control.return_value = EmailControl(
        EmailControlMode.FORCE_BREVO if brevo else EmailControlMode.OPEN,
        True,
        True,
        generation,
        IngressMode.S3_THEN_TABLE,
    )
    return control


def _event(environment: FiscalEnvironment = ENVIRONMENT) -> EmailEvent:
    return EmailEvent(
        environment, ISSUER, EVENT, ATTEMPT, RECIPIENT, DeliveryStatus.COMPLAINED, START
    )


@pytest.mark.arch("P-12")
@pytest.mark.arch("§10.4")
@pytest.mark.parametrize("brevo", [False, True])
def test_persisted_complaint_blocks_both_providers_until_retry_applies(
    brevo: bool, acceptance_stores: AcceptanceStores
) -> None:
    state, objects = acceptance_stores.state, acceptance_stores.objects
    control = _control(brevo=brevo)
    suppressions = SuppressionStore(state, _cipher())
    faults = MemoryFaultInjector(frozenset({AFTER_SUPPRESSION_PUT}))
    ingress = EmailIngress(
        ENVIRONMENT, control, objects, suppressions, faults, clock=MemoryClock(START)
    )
    factories = {provider: Mock() for provider in EmailProvider}
    guarded = GuardedEmailSender(
        state,
        control,
        suppressions,
        factories,
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=MemoryClock(START),
    )

    with pytest.raises(InjectedFault):
        ingress.receive(_event())

    request = EmailSendRequest(ATTEMPT, RECIPIENT, ())
    assert guarded.select(ISSUER, request.recipient) == DeliveryStatus.SUPPRESSED
    assert all(factory.call_count == 0 for factory in factories.values())
    ingress.receive(_event())
    assert guarded.select(ISSUER, request.recipient) == DeliveryStatus.SUPPRESSED


@pytest.mark.arch("P-13")
@pytest.mark.arch("§10.6")
def test_ingress_rejects_event_from_another_environment() -> None:
    state, objects = MemoryStateStore(), MemoryObjectStore()
    control = _control()
    suppressions = SuppressionStore(state, _cipher())
    ingress = EmailIngress(
        ENVIRONMENT, control, objects, suppressions, MemoryFaultInjector(), clock=MemoryClock(START)
    )
    with pytest.raises(ValueError, match="environment"):
        ingress.receive(_event(FiscalEnvironment.PRODUCTION))
    assert not suppressions.blocked(ISSUER, RECIPIENT)


@pytest.mark.arch("P-13")
@pytest.mark.arch("§1.1")
def test_dev_outside_allowlist_uses_only_simulator() -> None:
    state = MemoryStateStore()
    control = _control()
    factories = {provider: Mock() for provider in EmailProvider}
    sender = factories[EmailProvider.SIMULATOR].return_value
    sender.send.return_value = EmailSendResult(EmailSendStatus.ACCEPTED, "fixture")
    guarded = GuardedEmailSender(
        state,
        control,
        SuppressionStore(state, _cipher()),
        factories,
        dev=True,
        allowlist={ISSUER: frozenset({"allowlisted@example.test"})},
        environment=ENVIRONMENT,
        clock=MemoryClock(START),
    )
    assert guarded.select(ISSUER, RECIPIENT) == EmailProvider.SIMULATOR
    guarded.submit(ISSUER, EmailProvider.SIMULATOR, EmailSendRequest(ATTEMPT, RECIPIENT, ()))
    factories[EmailProvider.SIMULATOR].assert_called_once()
    assert sender.send.call_args.args[0].recipient == f"{ATTEMPT}.1@simulator.invalid"
    factories[EmailProvider.SES].assert_not_called()
    factories[EmailProvider.BREVO].assert_not_called()


@pytest.mark.arch("P-13")
@pytest.mark.arch("§10.2")
def test_no_brevo_credits_keeps_email_deferred() -> None:
    state = MemoryStateStore()
    control = _control(brevo=True)
    factories = {provider: Mock() for provider in EmailProvider}
    guarded = GuardedEmailSender(
        state,
        control,
        SuppressionStore(state, _cipher()),
        factories,
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=MemoryClock(START),
    )
    assert guarded.select(ISSUER, RECIPIENT) == DeliveryStatus.DEFERRED_QUOTA
    assert all(factory.call_count == 0 for factory in factories.values())


@pytest.mark.arch("P-12")
@pytest.mark.arch("§10.4")
def test_sealed_generation_replays_before_normal_ingress_resumes(
    acceptance_stores: AcceptanceStores,
) -> None:
    state, objects = acceptance_stores.state, acceptance_stores.objects
    control = _control(generation=2)
    control.read_email_control.return_value = EmailControl(
        EmailControlMode.PAUSED_RESTORE, False, False, 2, IngressMode.S3_ONLY
    )
    suppressions = SuppressionStore(state, _cipher())
    ingress = EmailIngress(
        ENVIRONMENT, control, objects, suppressions, MemoryFaultInjector(), clock=MemoryClock(START)
    )
    ingress.receive(_event())
    assert not suppressions.blocked(ISSUER, RECIPIENT)
    page = SuppressionReplay(ENVIRONMENT, objects, suppressions).page(2, limit=7)
    assert (page.enumerated, page.applied, page.next_cursor) == (1, 1, None)
    assert suppressions.blocked(ISSUER, RECIPIENT)


@pytest.mark.arch("P-13")
@pytest.mark.arch("§10.5")
def test_ses_ambiguous_failure_is_recorded_and_replay_never_resends(
    acceptance_stores: AcceptanceStores,
) -> None:
    state, objects = acceptance_stores.state, acceptance_stores.objects
    clock = MemoryClock(START)
    cipher = _cipher()
    client = Mock()
    client.meta.config.retries = {"total_max_attempts": 1}
    client.send_email.side_effect = ClientError(
        {
            "ResponseMetadata": {
                "HTTPStatusCode": 503,
                "HTTPHeaders": {},
                "HostId": "",
                "RequestId": "fixture",
                "RetryAttempts": 0,
            },
            "Error": {"Code": "Unavailable"},
        },
        "SendEmail",
    )
    sender = SesEmailSender(
        client, objects, "source@example.test", configuration_set="fixture", environment=ENVIRONMENT
    )
    guard = GuardedEmailSender(
        state,
        _control(),
        SuppressionStore(state, cipher),
        {EmailProvider.SES: lambda: sender},
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=MemoryClock(START),
    )
    journal = DeliveryJournal(objects, cipher)
    processor = DeliverNotice(journal, guard, clock, RecordingTransitionObserver(), store=state)
    progress = DocumentProgress(AdmissionTarget(ISSUER, ENVIRONMENT), "fixture-doc", 1)
    notice = DeliveryNotice(progress, "initial-rev1", ATTEMPT, RECIPIENT, (), False)

    pending = processor.prepare(notice)
    state.transact(processor.prepare(notice).operations)

    assert pending.operations
    assert state.get_strong(delivery_key(notice)) is not None
    assert journal.recorded(notice) == DeliveryStatus.UNCERTAIN
    request = objects.get(f"{notice.prefix}/request.json")
    assert request is not None and RECIPIENT.encode() not in request.content
    assert journal.started_at(notice) == START
    client.send_email.assert_called_once()


@pytest.mark.arch("P-12")
@pytest.mark.arch("§10.4")
def test_complaint_after_empty_count_before_reopen_already_blocks_recipient(
    acceptance_stores: AcceptanceStores,
) -> None:
    state, objects = acceptance_stores.state, acceptance_stores.objects
    control = _control()
    suppressions = SuppressionStore(state, _cipher())
    ingress = EmailIngress(
        ENVIRONMENT, control, objects, suppressions, MemoryFaultInjector(), clock=MemoryClock(START)
    )
    replay = SuppressionReplay(ENVIRONMENT, objects, suppressions)
    assert replay.page(2, limit=7).enumerated == 0
    control.read_email_control.return_value = EmailControl(
        EmailControlMode.PAUSED_RESTORE, False, False, 2, IngressMode.S3_THEN_TABLE
    )
    ingress.receive(_event())
    reopened = _control()
    factory = Mock()
    guarded = GuardedEmailSender(
        state,
        reopened,
        suppressions,
        {EmailProvider.SES: factory},
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=MemoryClock(START),
    )
    assert guarded.select(ISSUER, RECIPIENT) == DeliveryStatus.SUPPRESSED
    factory.assert_not_called()


@pytest.mark.arch("P-12(d) §10.4")
def test_pending_barrier_blocks_both_channels_when_table_apply_fails_after_c2(
    acceptance_stores: AcceptanceStores, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, objects = acceptance_stores.state, acceptance_stores.objects
    control = _control()
    control.read_email_control.return_value = EmailControl(
        EmailControlMode.PAUSED_RESTORE, False, False, 2, IngressMode.S3_THEN_TABLE
    )
    suppressions = SuppressionStore(state, _cipher())
    ingress = EmailIngress(
        ENVIRONMENT, control, objects, suppressions, MemoryFaultInjector(), clock=MemoryClock(START)
    )
    replay = SuppressionReplay(ENVIRONMENT, objects, suppressions)
    assert replay.page(2, limit=7).applied == 0
    factories = {EmailProvider.SES: Mock(), EmailProvider.BREVO: Mock()}
    guards = _ready_provider_guards(state, suppressions, factories)
    fingerprint = suppressions.fingerprint(RECIPIENT)
    barrier = StateKey(f"SUPPRESSION#{fingerprint}", "SCOPE#GLOBAL")

    with monkeypatch.context() as failed_apply:
        failed_apply.setattr(suppressions, "apply", Mock(side_effect=WriteConflict()))
        with pytest.raises(WriteConflict):
            ingress.receive(_event())
    pending = state.get_strong(barrier)
    assert pending is not None and pending.attributes["state"] == PENDING_BARRIER
    assert objects.list_prefix("suppressions/gen-2/", limit=2).objects
    assert not suppressions.applied(fingerprint, EVENT)
    request = EmailSendRequest(ATTEMPT, RECIPIENT, ())
    assert all(
        guard.submit(ISSUER, provider, request) == DeliveryStatus.SUPPRESSED
        for provider, guard in guards.items()
    )
    assert all(factory.call_count == 0 for factory in factories.values())
    page = replay.page(2, limit=7)
    assert (page.enumerated, page.applied, page.next_cursor) == (1, 1, None)
    assert suppressions.applied(fingerprint, EVENT)


def _ready_provider_guards(
    state: StateStore, suppressions: SuppressionStore, factories: dict[EmailProvider, Mock]
) -> dict[EmailProvider, GuardedEmailSender]:
    state.transact((StatePut(StateItem(BREVO_CREDITS, {"remaining": 5})),))
    guards = {
        provider: GuardedEmailSender(
            state,
            _control(brevo=provider == EmailProvider.BREVO),
            suppressions,
            factories,
            dev=False,
            allowlist={ISSUER: frozenset({RECIPIENT})},
            environment=ENVIRONMENT,
            clock=MemoryClock(START),
        )
        for provider in factories
    }
    assert all(guard.select(ISSUER, RECIPIENT) == provider for provider, guard in guards.items())
    return guards


@pytest.mark.arch("§10.3")
def test_signed_invoice_without_email_archives_a_physical_ride() -> None:
    rig = SigningTestRig(_generate_identity())
    document, signing = rig.adjudicate()
    series = rig.series
    queue = MemoryQueue()
    publisher = OutboxPublisher(
        series.state,
        series.queue,
        series.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=series.observer,
        delivery_queue=queue,
    )
    assert series.outbox.publish_pending(signing, SCOPE.environment)
    assert series.process(signing) == OutboxEffectOutcome.APPLIED
    (intent,) = tuple(
        key
        for key in series.intents(document)
        if series.attributes(key)["operation"] == DeliveryOperation.INITIAL
    )
    journal = DeliveryJournal(series.objects, _cipher())
    sender = GuardedEmailSender(
        series.state,
        _control(),
        SuppressionStore(series.state, _cipher()),
        {},
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=MemoryClock(START),
    )
    source = DeliverySource(
        series.state,
        series.objects,
        AdmissionJournal(series.objects),
        RideArchive(series.objects, InvoiceRide()),
    )
    delivery = DeliverNotice(journal, sender, series.clock, series.observer, store=series.state)
    worker = DeliveryWorker(publisher, source, journal, delivery, series.clock)

    assert publisher.publish_pending(intent, SCOPE.environment)
    assert (
        worker.process(intent, SCOPE.environment, 1, DeliveryOperation.INITIAL)
        == OutboxEffectOutcome.APPLIED
    )

    (message,) = queue.messages()
    assert message.resource_id == document
    signed = f"delivered/{SCOPE.environment}/{SCOPE.issuer_id}/{document}/rev-1.signed.ride.pdf"
    saved = series.objects.get(signed)
    assert saved is not None and saved.content.startswith(b"%PDF-")
    progress = DocumentProgress(SCOPE.target, document, 1)
    notice = journal.restore(progress, "initial-rev1")
    assert notice is not None and journal.recorded(notice) == DeliveryStatus.PHYSICAL_DELIVERY


@pytest.mark.arch("P-13")
@pytest.mark.arch("§10.2")
def test_deferral_has_one_separate_feed_event_and_resumes_after_recharge() -> None:
    state, objects, clock = MemoryStateStore(), MemoryObjectStore(), MemoryClock(START)
    cipher = _cipher()
    control = _control(brevo=True)
    factory = Mock()
    factory.return_value.send.return_value = EmailSendResult(EmailSendStatus.ACCEPTED, "fixture")
    guarded = GuardedEmailSender(
        state,
        control,
        SuppressionStore(state, cipher),
        {EmailProvider.BREVO: factory},
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=clock,
    )
    journal = DeliveryJournal(objects, cipher)
    processor = DeliverNotice(journal, guarded, clock, RecordingTransitionObserver(), store=state)
    target = AdmissionTarget(ISSUER, ENVIRONMENT)
    progress = DocumentProgress(target, "fixture-doc", 1)
    notice = DeliveryNotice(progress, "initial-rev1", ATTEMPT, RECIPIENT, (), False)
    header = document_header_key(progress.identifier)
    state.transact(
        (
            StatePut(
                StateItem(
                    header,
                    {
                        "fiscalStatus": FiscalStatus.SIGNED,
                        "revision": 1,
                    },
                )
            ),
        )
    )

    deferred = processor.prepare(notice)
    assert deferred.retry_at is not None
    state.transact(deferred.operations)
    assert processor.prepare(notice).operations == ()
    factory.assert_not_called()
    (event,) = ChangeFeed(state, clock, bytes(range(32))).changes(target, None, 7).entries
    assert (event.event_type, event.fiscal_status) == (
        FeedEventType.DELIVERY_DEFERRED,
        FiscalStatus.SIGNED,
    )

    state.transact((StatePut(StateItem(BREVO_CREDITS, {"remaining": 1})),))
    newer = DeliveryNotice(progress, "authorized-rev1", EVENT, RECIPIENT, (), True)
    assert processor.prepare(newer).retry_at is not None
    factory.assert_not_called()
    state.transact(processor.prepare(notice).operations)
    assert journal.recorded(notice) == DeliveryStatus.SENT
    credits = state.get_strong(BREVO_CREDITS)
    assert credits is not None and credits.attributes["remaining"] == 0
    factory.return_value.send.assert_called_once()


@pytest.mark.arch("§10.6")
def test_authenticated_brevo_complaint_correlates_to_its_attempt_and_remains_suppressed() -> None:
    state, objects, clock = MemoryStateStore(), MemoryObjectStore(), MemoryClock(START)
    cipher = _cipher()
    observer = RecordingTransitionObserver()
    attempts = DeliveryAttemptIndex(state, cipher, observer)
    suppressions = SuppressionStore(state, cipher)
    control = _control(brevo=True)
    state.transact((StatePut(StateItem(BREVO_CREDITS, {"remaining": 2})),))
    sender = Mock()
    sender.send.return_value = EmailSendResult(EmailSendStatus.ACCEPTED, "fixture")
    guarded = GuardedEmailSender(
        state,
        control,
        suppressions,
        {EmailProvider.BREVO: lambda: sender},
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=clock,
    )
    journal = DeliveryJournal(objects, cipher)
    delivery = DeliverNotice(journal, guarded, clock, observer, store=state, attempts=attempts)
    progress = DocumentProgress(AdmissionTarget(ISSUER, ENVIRONMENT), "fixture-doc", 1)
    notice = DeliveryNotice(progress, "initial-rev1", ATTEMPT, RECIPIENT, (), False)
    state.transact(delivery.prepare(notice).operations)
    ingress = EmailIngress(
        ENVIRONMENT,
        control,
        objects,
        suppressions,
        MemoryFaultInjector(),
        attempts=attempts,
        clock=clock,
    )
    handler = EmailEventHandler(
        ingress,
        attempts,
        ENVIRONMENT,
        ses_topic="fixture-topic",
        brevo_secret=b"fixture",
        dev=False,
    )
    event = {
        "event": "spam",
        "email": RECIPIENT,
        "id": 2,
        "ts_event": int(START.timestamp()),
        "X-Mailin-custom": f"deliveryAttemptId:{ATTEMPT}|environment:{ENVIRONMENT}",
    }
    with pytest.raises(ValueError, match="credential"):
        handler.brevo(event, b"wrong")
    handler.brevo(event, b"fixture")
    handler.brevo({**event, "event": "delivered", "id": 1}, b"fixture")
    row = state.get_strong(delivery_key(notice))
    assert row is not None and row.attributes["status"] == DeliveryStatus.COMPLAINED
    assert suppressions.blocked(ISSUER, RECIPIENT)
    sender.send.assert_called_once()


@pytest.mark.arch("§10.3")
def test_malformed_optional_delivery_address_is_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid delivery address"):
        delivery_recipient({"deliveryEmail": "fixture@"})


@pytest.mark.arch("§10.4")
def test_control_failure_after_cache_expiry_keeps_both_providers_closed() -> None:
    clock = MemoryClock(START)
    client = Mock()
    client.get_parameter.side_effect = [
        {
            "Parameter": {
                "Value": (
                    '{"mode":"OPEN","ses":true,"brevo":true,'
                    '"ingressGeneration":2,"ingressMode":"S3_THEN_TABLE"}'
                )
            }
        },
        {"Parameter": {"Value": '{"mode":"OPEN"}'}},
    ]
    control = SsmEmailControl(client, "/invoicing/dev/email/control", clock)
    state = MemoryStateStore()
    factory = Mock()
    guarded = GuardedEmailSender(
        state,
        control,
        SuppressionStore(state, _cipher()),
        {EmailProvider.SES: factory},
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=clock,
    )
    assert guarded.select(ISSUER, RECIPIENT) == EmailProvider.SES
    clock.advance(timedelta(seconds=10))
    assert guarded.select(ISSUER, RECIPIENT) == DeliveryStatus.DEFERRED_QUOTA
    factory.assert_not_called()


@pytest.mark.arch("P-12")
@pytest.mark.arch("§10.4")
def test_sealed_webhook_persists_without_attempt_row_in_destination_table() -> None:
    state, objects = MemoryStateStore(), MemoryObjectStore()
    control = _control()
    control.read_email_control.return_value = EmailControl(
        EmailControlMode.PAUSED_RESTORE, False, False, 2, IngressMode.S3_ONLY
    )
    cipher = _cipher()
    suppressions = SuppressionStore(state, cipher)
    index = DeliveryAttemptIndex(state, cipher, RecordingTransitionObserver())
    ingress = EmailIngress(
        ENVIRONMENT,
        control,
        objects,
        suppressions,
        MemoryFaultInjector(),
        attempts=index,
        clock=MemoryClock(START),
    )
    handler = EmailEventHandler(
        ingress,
        index,
        ENVIRONMENT,
        ses_topic="fixture-topic",
        brevo_secret=b"fixture",
        dev=False,
    )

    handler.brevo(
        {
            "event": "spam",
            "email": RECIPIENT,
            "id": 2,
            "ts_event": int(START.timestamp()),
            "X-Mailin-custom": f"deliveryAttemptId:{ATTEMPT}|environment:{ENVIRONMENT}",
        },
        b"fixture",
    )

    assert not suppressions.blocked(ISSUER, RECIPIENT)
    replay = SuppressionReplay(ENVIRONMENT, objects, suppressions).page(2, limit=7)
    assert (replay.enumerated, replay.applied) == (1, 1)
    assert suppressions.blocked(ISSUER, RECIPIENT)


@pytest.mark.arch("§1.1")
def test_certification_allowlist_cannot_authorize_a_different_issuer() -> None:
    state = MemoryStateStore()
    guard = GuardedEmailSender(
        state,
        _control(),
        SuppressionStore(state, _cipher()),
        {},
        dev=False,
        allowlist={"other-issuer": frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=MemoryClock(START),
    )
    assert guard.select(ISSUER, RECIPIENT) == DeliveryStatus.PHYSICAL_DELIVERY


@pytest.mark.arch("P-12")
def test_barrier_without_object_stays_blocked_and_marks_manual_review_once() -> None:
    state, objects, clock = MemoryStateStore(), MemoryObjectStore(), MemoryClock(START)
    suppressions = SuppressionStore(state, _cipher())
    faults = MemoryFaultInjector(frozenset({AFTER_SUPPRESSION_BARRIER}))
    ingress = EmailIngress(ENVIRONMENT, _control(), objects, suppressions, faults, clock=clock)
    with pytest.raises(InjectedFault):
        ingress.receive(_event())
    observer = RecordingTransitionObserver()
    replay = SuppressionReplay(ENVIRONMENT, objects, suppressions)
    reconciler = SuppressionBarrierReconciler(
        state, objects, replay, clock=clock, observer=observer
    )
    key = StateKey(f"SUPPRESSION#{suppressions.fingerprint(RECIPIENT)}", "SCOPE#GLOBAL")

    clock.advance(timedelta(minutes=2))
    assert not reconciler.reconcile(key)
    pending = state.get_strong(key)
    assert pending is not None and "manualReviewAt" not in pending.attributes
    assert pending.attributes[DUE_TIME] == epoch_ms(START + timedelta(minutes=4))
    clock.advance(timedelta(hours=24))
    assert not reconciler.reconcile(key)
    assert not reconciler.reconcile(key)

    assert suppressions.blocked(ISSUER, RECIPIENT)
    assert observer.metrics.count("SUPPRESSION_BARRIER_STALE") == 1


@pytest.mark.arch("§10.1")
def test_calibrated_reconciliation_permits_only_one_marked_retry(
    acceptance_stores: AcceptanceStores,
) -> None:
    state, objects = acceptance_stores.state, acceptance_stores.objects
    clock = MemoryClock(START)
    cipher = _cipher()
    observer = RecordingTransitionObserver()
    index = DeliveryAttemptIndex(state, cipher, observer)
    sender = Mock()
    sender.send.side_effect = (
        EmailSendResult(EmailSendStatus.UNCERTAIN),
        EmailSendResult(EmailSendStatus.UNCERTAIN),
    )
    guarded = GuardedEmailSender(
        state,
        _control(),
        SuppressionStore(state, cipher),
        {EmailProvider.SES: lambda: sender},
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=clock,
    )
    journal = DeliveryJournal(objects, cipher)
    processor = DeliverNotice(
        journal,
        guarded,
        clock,
        observer,
        store=state,
        attempts=index,
        reconcile_after=timedelta(minutes=2),
    )
    target = AdmissionTarget(ISSUER, ENVIRONMENT)
    notice = DeliveryNotice(
        DocumentProgress(target, "fixture-doc", 1), "initial-rev1", ATTEMPT, RECIPIENT, (), False
    )
    first = processor.prepare(notice)
    assert first.retry_at is not None
    state.transact(first.operations)
    clock.advance(timedelta(minutes=2))
    settled = processor.prepare(notice)
    assert settled.retry_at is None
    state.transact(settled.operations)
    assert processor.prepare(notice).operations == ()

    first_id, second_id = (call.args[0].delivery_attempt_id for call in sender.send.call_args_list)
    assert first_id == ATTEMPT and second_id != ATTEMPT
    second_attempt = objects.get(f"{notice.prefix}/{second_id}.attempt.json")
    assert second_attempt is not None and b'"possibleDuplicate":true' in second_attempt.content


@pytest.mark.arch("§10.1")
def test_issuer_reputation_hold_prevents_switching_to_brevo() -> None:
    state = MemoryStateStore()
    state.transact(
        (
            StatePut(StateItem(BREVO_CREDITS, {"remaining": 5})),
            StatePut(
                StateItem(StateKey(f"EMAIL_SUSPENSION#{ISSUER}", "STATE"), {"cause": "REPUTATION"})
            ),
        )
    )
    factories = {provider: Mock() for provider in EmailProvider}
    guard = GuardedEmailSender(
        state,
        _control(brevo=True),
        SuppressionStore(state, _cipher()),
        factories,
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=MemoryClock(START),
    )
    assert guard.select(ISSUER, RECIPIENT) == DeferReason.ISSUER_SUSPENDED
    assert all(factory.call_count == 0 for factory in factories.values())


@pytest.mark.arch("P-12")
def test_ses_checks_suppression_again_after_loading_attachments() -> None:
    state, objects = MemoryStateStore(), MemoryObjectStore()
    suppressions = SuppressionStore(state, _cipher())
    client = Mock()
    client.meta.config.retries = {"total_max_attempts": 1}
    reference = objects.put_if_absent("delivered/fixture.ride.pdf", b"fixture")
    store = Mock(wraps=objects)

    def attachment_read(key: str, *, version_id: str | None = None) -> StoredObject | None:
        suppressions.put_barrier(
            suppressions.fingerprint(RECIPIENT),
            EVENT,
            "fixture-event",
            START,
            environment=ENVIRONMENT,
        )
        return objects.get(key, version_id=version_id)

    store.get.side_effect = attachment_read
    sender = SesEmailSender(
        client, store, "source@example.test", configuration_set="fixture", environment=ENVIRONMENT
    )
    guard = GuardedEmailSender(
        state,
        _control(),
        suppressions,
        {EmailProvider.SES: lambda: sender},
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=MemoryClock(START),
    )
    result = guard.submit(
        ISSUER, EmailProvider.SES, EmailSendRequest(ATTEMPT, RECIPIENT, (reference,))
    )

    assert result == EmailSendResult(EmailSendStatus.SUPPRESSED)
    client.send_email.assert_not_called()


@pytest.mark.arch("§1.1 §10.1")
@pytest.mark.parametrize(
    ("ses_enabled", "expected"),
    [(True, EmailProvider.SES), (False, DeliveryStatus.DEFERRED_QUOTA)],
)
def test_dev_ses_uses_exact_issuer_recipient_and_does_not_fall_back_to_brevo(
    ses_enabled: bool, expected: EmailProvider | DeliveryStatus
) -> None:
    state = MemoryStateStore()
    state.transact((StatePut(StateItem(BREVO_CREDITS, {"remaining": 5})),))
    control = Mock()
    control.read_email_control.return_value = EmailControl(
        EmailControlMode.OPEN, ses_enabled, True, 1, IngressMode.S3_THEN_TABLE
    )
    guard = GuardedEmailSender(
        state,
        control,
        SuppressionStore(state, _cipher()),
        {provider: Mock() for provider in EmailProvider},
        dev=True,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=MemoryClock(START),
    )
    assert guard.select(ISSUER, RECIPIENT) == expected
    assert guard.select("different-issuer", RECIPIENT) == EmailProvider.SIMULATOR
