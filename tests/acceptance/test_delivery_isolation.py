from datetime import timedelta
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from invoicing.adapters.email.email_event_handler import EmailEventHandler
from invoicing.adapters.email.ses_email_sender import SesEmailSender
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.email_ingress import EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.document_progress import DocumentProgress
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_delivery_safety import (
    ATTEMPT,
    ENVIRONMENT,
    EVENT,
    ISSUER,
    RECIPIENT,
    START,
)
from tests.fakes.mail_controls import cipher as _cipher
from tests.fakes.mail_controls import control as _control
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_object_store import MemoryObjectStore
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

HEALTHY_ISSUER = "healthy-issuer"
SUSPENSION = StatePut(
    StateItem(StateKey(f"EMAIL_SUSPENSION#{ISSUER}", "STATE"), {"cause": "REPUTATION"})
)


@pytest.mark.arch("§10.1")
@pytest.mark.parametrize(
    ("blocked_allowlist", "setup"),
    [
        (frozenset({RECIPIENT}), (SUSPENSION,)),
        (frozenset[str](), ()),
    ],
    ids=["issuer-reputation-hold", "certification-recipient-outside-allowlist"],
)
def test_one_issuer_on_hold_does_not_stop_email_of_other_issuers(
    blocked_allowlist: frozenset[str], setup: tuple[StatePut, ...]
) -> None:
    state, objects, clock = MemoryStateStore(), MemoryObjectStore(), MemoryClock(START)
    cipher = _cipher()
    factory = Mock()
    factory.return_value.send.return_value = EmailSendResult(EmailSendStatus.ACCEPTED, "fixture")
    guarded = GuardedEmailSender(
        state,
        _control(),
        SuppressionStore(state, cipher),
        {EmailProvider.SES: factory},
        dev=False,
        allowlist={ISSUER: blocked_allowlist, HEALTHY_ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=clock,
    )
    journal = DeliveryJournal(objects, cipher)
    processor = DeliverNotice(journal, guarded, clock, RecordingTransitionObserver(), store=state)
    held = DocumentProgress(AdmissionTarget(ISSUER, ENVIRONMENT), "held-doc", 1)
    healthy = DocumentProgress(AdmissionTarget(HEALTHY_ISSUER, ENVIRONMENT), "healthy-doc", 1)
    state.transact(
        (
            *setup,
            *(
                StatePut(
                    StateItem(
                        document_header_key(progress.identifier),
                        {"fiscalStatus": FiscalStatus.SIGNED, "revision": 1},
                    )
                )
                for progress in (held, healthy)
            ),
        )
    )
    state.transact(
        processor.prepare(
            DeliveryNotice(held, "initial-rev1", ATTEMPT, RECIPIENT, (), False)
        ).operations
    )

    notice = DeliveryNotice(healthy, "initial-rev1", EVENT, RECIPIENT, (), False)
    state.transact(processor.prepare(notice).operations)

    assert journal.recorded(notice) == DeliveryStatus.SENT
    factory.return_value.send.assert_called_once()


@pytest.mark.arch("§10.1")
def test_throttled_ses_send_is_not_left_uncertain_and_reaches_a_provider_later() -> None:
    state, objects, clock = MemoryStateStore(), MemoryObjectStore(), MemoryClock(START)
    cipher = _cipher()
    client = Mock()
    client.meta.config.retries = {"total_max_attempts": 1}
    client.send_email.side_effect = (
        ClientError(
            {
                "ResponseMetadata": {
                    "HTTPStatusCode": 429,
                    "HTTPHeaders": {},
                    "HostId": "",
                    "RequestId": "fixture",
                    "RetryAttempts": 0,
                },
                "Error": {"Code": "TooManyRequestsException"},
            },
            "SendEmail",
        ),
        {"MessageId": "fixture"},
    )
    sender = SesEmailSender(
        client, objects, "source@example.test", configuration_set="fixture", environment=ENVIRONMENT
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
    processor = DeliverNotice(journal, guarded, clock, RecordingTransitionObserver(), store=state)
    progress = DocumentProgress(AdmissionTarget(ISSUER, ENVIRONMENT), "fixture-doc", 1)
    notice = DeliveryNotice(progress, "initial-rev1", ATTEMPT, RECIPIENT, (), False)

    state.transact(processor.prepare(notice).operations)
    clock.advance(timedelta(minutes=5))
    retried = processor.prepare(notice)
    if retried.operations:
        state.transact(retried.operations)

    assert client.send_email.call_count == 2


@pytest.mark.arch("§10.4")
def test_complaint_for_attempt_missing_from_table_still_blocks_recipient() -> None:
    state, objects, clock = MemoryStateStore(), MemoryObjectStore(), MemoryClock(START)
    cipher = _cipher()
    suppressions = SuppressionStore(state, cipher)
    index = DeliveryAttemptIndex(state, cipher, RecordingTransitionObserver())
    ingress = EmailIngress(
        ENVIRONMENT,
        _control(),
        objects,
        suppressions,
        MemoryFaultInjector(),
        attempts=index,
        clock=clock,
    )
    handler = EmailEventHandler(
        ingress, index, ENVIRONMENT, ses_topic="fixture-topic", brevo_secret=b"fixture", dev=False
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

    assert suppressions.blocked(HEALTHY_ISSUER, RECIPIENT)
