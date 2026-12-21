from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import pytest

from invoicing.application.delivery.delivery_journal import delivery_key
from invoicing.application.delivery.delivery_notice import DeliveryNotice
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_worker import DeliveryWorker
from invoicing.application.delivery.email_event import EmailEvent
from invoicing.application.delivery.unknown_delivery_attempt import UnknownDeliveryAttempt
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.application.restore.restore_deliveries import RestoreDeliveries
from invoicing.domain.states.delivery_status import DeliveryStatus
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.ingress_mode import IngressMode
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation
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
    done = rig.state.get_strong(KEY)
    assert restore.recover(ENVIRONMENT) == 0
    assert rig.state.get_strong(KEY) == done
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
    done = rig.state.get_strong(KEY)
    assert done and restore.recover(ENVIRONMENT) == 1
    pending = rig.state.get_strong(KEY)
    assert pending and pending.attributes["state"] == IntentStatus.PENDING
    previous_version = done.attributes["version"]
    assert type(previous_version) is int and pending.attributes["version"] == previous_version + 1
    assert restore.recover(ENVIRONMENT) == 1
    assert rig.state.get_strong(KEY) == pending
    _redrive(rig, False)
    assert rig.state.get_strong(ledger.key) == ledger
    rig.sender.send.assert_called_once()


@pytest.mark.parametrize("original", [True, False], ids=["original", "successor"])
def test_restore_rejects_missing_attempt_evidence_before_requeue(original: bool) -> None:
    rig, notice = _accepted_without_response()
    restore = _recover(rig, notice)
    _redrive(rig, False)
    retry = rig.sender.send.call_args.args[0].delivery_attempt_id
    attempt = ATTEMPT if original else retry
    rig.objects.mark_deleted(f"{notice.prefix}/{attempt}.attempt.json")
    rig.objects.mark_deleted(f"{notice.prefix}/{attempt}.result.json")
    if original:
        rig.state.transact((StateDelete(delivery_key(notice)),))
    done = rig.state.get_strong(KEY)
    with pytest.raises(ValueError, match="Missing delivery evidence"):
        restore.recover(ENVIRONMENT)
    assert rig.state.get_strong(KEY) == done
    rig.sender.send.assert_called_once()


def test_concurrent_delivery_recovery_preserves_the_first_pending_version() -> None:
    rig, notice = _accepted_without_response()
    restore = _recover(rig, notice)
    _redrive(rig, False)
    commit = rig.state.transact

    def compete(operations: tuple[StateOperation, ...]) -> None:
        with patch.object(rig.state, "transact", commit):
            assert restore.recover(ENVIRONMENT) == 1
        commit(operations)

    with patch.object(rig.state, "transact", compete), pytest.raises(PreconditionFailed):
        restore.recover(ENVIRONMENT)
    winner = rig.state.get_strong(KEY)
    assert winner and winner.attributes["state"] == IntentStatus.PENDING
    assert restore.recover(ENVIRONMENT) == 1
    assert rig.state.get_strong(KEY) == winner
    rig.sender.send.assert_called_once()


def _restore_before_attempt(original: GuardRig) -> RestoreDeliveries:
    restored = GuardRig()
    restored.fiscal_header(fiscalStatus=FiscalStatus.AUTHORIZED)
    return RestoreDeliveries(
        restored.state,
        original.objects,
        original.journal,
        restored.index,
        delivery=restored.processor(),
        clock=restored.clock,
    )


@pytest.mark.parametrize("lost", ["attempt", "original", "result"])
def test_restore_before_attempt_requires_traceable_successor(lost: str) -> None:
    rig, notice = _accepted_without_response()
    _recover(rig, notice)
    _redrive(rig, False)
    if lost != "result":
        rig.objects.mark_deleted(f"{notice.prefix}/{ATTEMPT}.attempt.json")
    if lost != "attempt":
        rig.objects.mark_deleted(f"{notice.prefix}/{ATTEMPT}.result.json")
    restore = _restore_before_attempt(rig)
    if lost == "result":
        assert restore.recover(ENVIRONMENT) == 1
        return
    cause = "evidence for result" if lost == "attempt" else "orphaned"
    with pytest.raises(ValueError, match=cause):
        restore.recover(ENVIRONMENT)


@pytest.mark.parametrize("throttled", [False, True])
def test_restore_distinguishes_terminal_rejection_from_throttled_successor(throttled: bool) -> None:
    rig = GuardRig()
    fiscal_artifacts(rig)
    notice = source(rig).load(PROGRESS, REQUEST, ATTEMPT, authorized=True)
    assert notice
    reply = EmailSendStatus.THROTTLED if throttled else EmailSendStatus.REJECTED
    rig.sender.send.side_effect = [
        EmailSendResult(reply),
        EmailSendResult(EmailSendStatus.ACCEPTED),
    ]
    processor = rig.processor()
    rig.state.transact(processor.prepare(notice).operations)
    restore = _restore_before_attempt(rig)
    assert restore.recover(ENVIRONMENT) == int(throttled)
    if not throttled:
        return
    rig.clock.advance(timedelta(minutes=1))
    rig.state.transact(processor.prepare(notice).operations)
    rig.objects.mark_deleted(f"{notice.prefix}/{ATTEMPT}.result.json")
    with pytest.raises(ValueError, match="orphaned"):
        _restore_before_attempt(rig).recover(ENVIRONMENT)


def test_completed_intent_without_any_attempt_proof_cannot_restart() -> None:
    rig = GuardRig()
    fiscal_artifacts(rig)
    notice = source(rig).load(PROGRESS, REQUEST, ATTEMPT, authorized=True)
    assert notice
    rig.journal.request(notice)
    restore = RestoreDeliveries(
        rig.state, rig.objects, rig.journal, rig.index, delivery=rig.processor(), clock=rig.clock
    )
    assert restore.recover(ENVIRONMENT) == 1
    _redrive(rig, False)
    rig.objects.mark_deleted(f"{notice.prefix}/{ATTEMPT}.attempt.json")
    rig.objects.mark_deleted(f"{notice.prefix}/{ATTEMPT}.result.json")
    rig.state.transact((StateDelete(delivery_key(notice)),))
    with (
        patch.object(rig.index, "started_at", side_effect=UnknownDeliveryAttempt),
        pytest.raises(ValueError, match="Missing delivery evidence"),
    ):
        restore.recover(ENVIRONMENT)
    rig.sender.send.assert_called_once()


def test_restore_blocks_indexed_successor_without_attempt_record() -> None:
    rig, notice = _accepted_without_response()
    restore = _recover(rig, notice)
    rig.sender.send.side_effect = InjectedFault("Lost successor response")
    with pytest.raises(InjectedFault):
        _redrive(rig, False)
    retry = rig.sender.send.call_args.args[0].delivery_attempt_id
    rig.objects.mark_deleted(f"{notice.prefix}/{retry}.attempt.json")
    published = rig.state.get_strong(KEY)
    with pytest.raises(ValueError, match="indexed attempt"):
        restore.recover(ENVIRONMENT)
    assert rig.state.get_strong(KEY) == published
    rig.sender.send.assert_called_once()


def test_restore_rejects_conflicting_successor_duplicate_marker() -> None:
    rig, notice = _accepted_without_response()
    restore = _recover(rig, notice)
    _redrive(rig, False)
    retry = rig.sender.send.call_args.args[0].delivery_attempt_id
    ledger = rig.state.get_strong(delivery_key(replace(notice, retry_attempt_id=retry)))
    assert ledger
    ledger.attributes["possibleDuplicate"] = False
    rig.state.transact((StatePut(ledger),))
    with pytest.raises(ValueError, match="Inconsistent delivery ledger"):
        restore.recover(ENVIRONMENT)
    rig.sender.send.assert_called_once()
