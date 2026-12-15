from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

import pytest

from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_journal import delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.guarded_email_sender import (
    BEFORE_FINAL_EMAIL_GUARD,
    GuardedEmailSender,
)
from invoicing.application.due_index import epoch_ms
from invoicing.application.feed.change_feed import ChangeFeed
from invoicing.application.feed.feed_event_type import FeedEventType
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.handlers.http_request import HttpRequest
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_range import StateRange
from tests.acceptance.test_delivery_guards import NOTICE, SES_BREAKER, WAITING, GuardRig
from tests.acceptance.test_delivery_safety import ENVIRONMENT, ISSUER, RECIPIENT, START
from tests.acceptance.test_invoice_admission import BODY, SCOPE, _client
from tests.acceptance.test_mail_reputation import SUSPENSION, _reputation
from tests.fakes.mail_controls import control as _control
from tests.fakes.memory_fault_injector import MemoryFaultInjector

pytestmark = pytest.mark.arch("§10.1")


def _suspend(rig: GuardRig) -> None:
    rig.state.transact((StatePut(StateItem(SUSPENSION, {"epoch": 0})),))


def test_suspended_issuer_defers_without_failover() -> None:
    rig = GuardRig()
    rig.credits(5)
    rig.fiscal_header()
    rig.state.transact(
        (StatePut(StateItem(SES_BREAKER, {"openUntil": epoch_ms(START + timedelta(minutes=5))})),)
    )
    _suspend(rig)
    effect = rig.processor().prepare(NOTICE)
    rig.state.transact(effect.operations)
    assert effect.retry_at == epoch_ms(START + timedelta(hours=1))
    row = rig.state.get_strong(delivery_key(NOTICE))
    assert row is not None
    assert (row.attributes["status"], row.attributes["deferReason"]) == (
        DeliveryStatus.DEFERRED_QUOTA,
        "ISSUER_SUSPENDED",
    )
    assert all(factory.call_count == 0 for factory in rig.factories.values())
    feed = ChangeFeed(rig.state, rig.clock, bytes(range(32)))
    (event,) = feed.changes(NOTICE.progress.target, None, 7).entries
    assert event.event_type == FeedEventType.DELIVERY_DEFERRED
    _assert_fiscal_admission(rig, "mail-suspension")


def test_suspension_written_before_send_blocks_send() -> None:
    rig = GuardRig()
    rig.credits(5)
    rig.fiscal_header()
    rig.control.read_email_control.return_value = _control(
        brevo=True
    ).read_email_control.return_value
    faults = Mock()

    def suspend_before_send(point: FaultPoint) -> None:
        if point == BEFORE_FINAL_EMAIL_GUARD:
            _suspend(rig)

    faults.hit.side_effect = suspend_before_send
    guard = GuardedEmailSender(
        rig.state,
        rig.control,
        rig.suppressions,
        rig.factories,
        dev=False,
        allowlist={ISSUER: frozenset({RECIPIENT})},
        environment=ENVIRONMENT,
        clock=rig.clock,
        faults=faults,
    )
    processor = DeliverNotice(
        rig.journal, guard, rig.clock, rig.observer, store=rig.state, attempts=rig.index
    )
    rig.state.transact(processor.prepare(NOTICE).operations)
    provider = rig.factories[EmailProvider.BREVO].return_value
    provider.send.assert_not_called()
    assert _reputation(rig).reactivate(ISSUER, "Reputation reviewed")
    faults.hit.side_effect = None
    rig.clock.advance(timedelta(hours=1))
    rig.state.transact(processor.prepare(NOTICE).operations)
    provider.send.assert_called_once()
    assert provider.send.call_args.args[0].delivery_attempt_id != NOTICE.attempt_id
    assert rig.journal.recorded_after_deferrals(NOTICE) == DeliveryStatus.SENT
    original = delivery_key(NOTICE)
    prefix = f"DELIVERY#{NOTICE.request_id}#"
    rows = rig.state.query_strong(
        StateRange(original.partition_key, prefix, f"{prefix}~"), limit=2
    ).items
    assert len(rows) == 1
    assert rows[0].key == original
    assert rows[0].attributes["status"] == DeliveryStatus.SENT
    assert not rig.state.query_strong(WAITING, limit=1).items


def test_deferred_notices_resume_in_order_after_reactivation() -> None:
    rig = GuardRig()
    rig.fiscal_header()
    _suspend(rig)
    processor = rig.processor()
    second = replace(NOTICE, request_id="second", intent_id="second-attempt")
    third = replace(NOTICE, request_id="third", intent_id="third-attempt")
    entries = (NOTICE, second, third)

    def apply(notice: DeliveryNotice) -> None:
        effect = processor.prepare(notice)
        if effect.operations:
            rig.state.transact(effect.operations)

    _ = tuple(map(apply, entries))
    assert _reputation(rig).reactivate(ISSUER, "Reputation reviewed")
    rig.clock.advance(timedelta(hours=1))
    apply(third)
    apply(second)
    _ = tuple(map(apply, entries))
    assert [call.args[0].delivery_attempt_id for call in rig.sender.send.call_args_list] == [
        notice.attempt_id for notice in entries
    ]


@pytest.mark.arch("§10.2 P-13")
def test_zero_brevo_balance_defers_mail_without_blocking_fiscal_admission() -> None:
    rig = GuardRig()
    rig.credits(0)
    rig.fiscal_header()
    rig.control.read_email_control.return_value = _control(
        brevo=True
    ).read_email_control.return_value
    effect = rig.processor().prepare(NOTICE)
    rig.state.transact(effect.operations)
    row = rig.state.get_strong(delivery_key(NOTICE))
    assert row is not None
    assert row.attributes["status"] == DeliveryStatus.DEFERRED_QUOTA
    assert row.attributes["deferReason"] == "QUOTA"
    _assert_fiscal_admission(rig, "mail-credit-exhaustion")


def _assert_fiscal_admission(rig: GuardRig, transport_key: str) -> None:
    scope = replace(SCOPE, issuer_id=ISSUER)
    admission = _client(rig.objects, rig.state, MemoryFaultInjector(), rig.clock)
    request = HttpRequest(
        "POST",
        f"/v1/issuers/{scope.issuer_id}/invoices",
        {"Idempotency-Key": transport_key},
        BODY,
    )
    assert admission.handle(scope, request).status_code == 202
