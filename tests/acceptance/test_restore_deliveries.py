from dataclasses import replace
from datetime import timedelta

import pytest

from invoicing.application.delivery.delivery_journal import delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_worker import DeliveryWorker
from invoicing.application.delivery.email_event import EmailEvent
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.application.restore.restore_deliveries import RestoreDeliveries
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.ingress_mode import IngressMode
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_key import StateKey
from tests.acceptance.test_delivery_guards import HEADER, PROGRESS, GuardRig
from tests.acceptance.test_delivery_safety import (
    ATTEMPT,
    ENVIRONMENT,
    EVENT,
    ISSUER,
    RECIPIENT,
    START,
)
from tests.fakes.delivery_setup import fiscal_artifacts, source
from tests.fakes.memory_delivery_queue import MemoryDeliveryQueue
from tests.fakes.memory_queue import MemoryQueue

pytestmark = pytest.mark.arch("§7.1 §7.4 §10.5 §17 P-03")
REQUEST = "delivery_redelivery-recover"
KEY = StateKey(HEADER.partition_key, f"INTENT#{ATTEMPT}")
RECONCILE = timedelta(minutes=2)


def _accepted_without_response() -> tuple[GuardRig, DeliveryNotice]:
    original = GuardRig()
    fiscal_artifacts(original)
    notice = source(original).load(PROGRESS, REQUEST, ATTEMPT, authorized=True)
    assert notice
    accepted: list[str] = []

    def lose_response(request: EmailSendRequest) -> None:
        accepted.append(request.delivery_attempt_id)
        raise InjectedFault("Lost provider response")

    original.sender.send.side_effect = lose_response
    with pytest.raises(InjectedFault):
        original.processor().prepare(notice)
    assert accepted == [ATTEMPT] and original.journal.recorded(notice) is None
    restored = GuardRig()
    restored.objects = original.objects
    restored.journal = original.journal
    restored.clock.advance(RECONCILE)
    restored.fiscal_header(fiscalStatus=FiscalStatus.AUTHORIZED)
    return restored, notice


def _recover(rig: GuardRig, notice: DeliveryNotice) -> RestoreDeliveries:
    restore = RestoreDeliveries(
        rig.state, rig.objects, rig.journal, rig.index, delivery=rig.processor(), clock=rig.clock
    )
    assert restore.recover(ENVIRONMENT) == 1
    pending = rig.state.get_strong(KEY)
    assert pending and pending.attributes["state"] == IntentStatus.PENDING
    assert pending.attributes["deliveryRequestId"] == REQUEST
    ledger = rig.state.get_strong(delivery_key(notice))
    assert ledger and ledger.attributes["status"] == DeliveryStatus.UNCERTAIN
    assert restore.recover(ENVIRONMENT) == 1
    assert rig.state.get_strong(KEY) == pending
    rig.sender.send.assert_not_called()
    return restore


def _redrive(rig: GuardRig, dead_letter: bool) -> None:
    queue = MemoryDeliveryQueue()
    outbox = OutboxPublisher(
        rig.state,
        MemoryQueue(),
        rig.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=rig.observer,
        delivery_queue=queue,
    )
    assert outbox.publish_pending(KEY, ENVIRONMENT)
    if dead_letter:
        queue.dead_letter()
    else:
        queue.expire()
    rig.clock.advance(timedelta(minutes=1))
    assert outbox.reconcile(KEY, ENVIRONMENT)
    message = queue.receive()
    assert message.intent_id == ATTEMPT
    assert queue.dead_letters() == ((message,) if dead_letter else ())
    worker = DeliveryWorker(outbox, source(rig), rig.journal, rig.processor(RECONCILE), rig.clock)

    def deliver() -> OutboxEffectOutcome:
        return worker.process(KEY, ENVIRONMENT, 1, DeliveryOperation.REDELIVERY)

    assert deliver() == OutboxEffectOutcome.APPLIED
    done = rig.state.get_strong(KEY)
    assert done and done.attributes["state"] == IntentStatus.DONE
    assert deliver() == OutboxEffectOutcome.ALREADY_DONE
    assert rig.state.get_strong(KEY) == done


@pytest.mark.parametrize("dead_letter", [False, True], ids=["expired", "dlq"])
def test_restore_authorized_redelivery_reconciles_lost_reply_by_attempt_tag(
    dead_letter: bool,
) -> None:
    rig, notice = _accepted_without_response()
    restore = _recover(rig, notice)
    control = rig.control.read_email_control.return_value
    rig.control.read_email_control.return_value = replace(control, ingress_mode=IngressMode.S3_ONLY)
    event = EmailEvent(
        ENVIRONMENT, ISSUER, EVENT, ATTEMPT, RECIPIENT, DeliveryStatus.DELIVERED, START
    )
    rig.ingress().receive(event)
    assert restore.reconcile(ENVIRONMENT) == 1
    ledger = rig.state.get_strong(delivery_key(notice))
    assert ledger and ledger.attributes["status"] == DeliveryStatus.DELIVERED
    assert ledger.attributes["eventId"] == EVENT
    rig.control.read_email_control.return_value = control
    _redrive(rig, dead_letter)
    assert restore.recover(ENVIRONMENT) == 0
    assert rig.state.get_strong(delivery_key(notice)) == ledger
    rig.sender.send.assert_not_called()


def test_restored_redelivery_allows_only_one_marked_successor_without_evidence() -> None:
    rig, notice = _accepted_without_response()
    restore = _recover(rig, notice)
    _redrive(rig, False)
    rig.sender.send.assert_called_once()
    retry = rig.sender.send.call_args.args[0].delivery_attempt_id
    assert retry != ATTEMPT
    ledger = rig.state.get_strong(delivery_key(replace(notice, retry_attempt_id=retry)))
    assert ledger and ledger.attributes["possibleDuplicate"] is True
    assert ledger.attributes["status"] == DeliveryStatus.SENT
    restore.recover(ENVIRONMENT)
    rig.sender.send.assert_called_once()
