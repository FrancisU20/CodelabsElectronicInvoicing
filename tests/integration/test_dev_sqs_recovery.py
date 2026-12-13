from contextlib import ExitStack
from datetime import UTC, datetime
from json import dumps, loads
from threading import Event
from time import monotonic
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from invoicing.adapters.sqs.fair_queue import FairQueue
from invoicing.application.admission.admission_reconciler import AdmissionReconciler
from invoicing.application.due_index import due_shard, epoch_ms
from invoicing.application.due_reconciler import DueReconciler
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_outbox_reconciliation import TIMING, _complete_once, _open_intent
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.recording_transition_observer import RecordingTransitionObserver
from tests.integration.acceptance_stores import AcceptanceStores
from tests.integration.aws_acceptance import RESOURCE_PREFIX, dev_session, isolated_stores

if TYPE_CHECKING:
    from mypy_boto3_sqs import SQSClient
    from mypy_boto3_sqs.literals import QueueAttributeNameType

RETENTION_SECONDS = 60
SQS_WAIT_SECONDS = 10


@pytest.mark.integration
@pytest.mark.arch("P-03 §7.1")
@pytest.mark.parametrize("failure", ("dlq", "expired"))
def test_dev_outbox_recovers_from_sqs_message_loss(failure: str) -> None:
    session = dev_session()
    sqs = session.client("sqs")
    name = f"{RESOURCE_PREFIX}-{uuid4().hex[:16]}"
    with ExitStack() as cleanup:
        queue_url, dead_url = _prepare_queue(sqs, name, failure, cleanup)
        stores = cleanup.enter_context(isolated_stores(session))
        clock = MemoryClock(datetime.now(UTC))
        outbox = OutboxPublisher(
            stores.state,
            FairQueue(sqs, queue_url),
            clock,
            TIMING,
            observer=RecordingTransitionObserver(),
        )
        intent = _open_intent(stores.state, clock, stores.objects)
        assert outbox.publish_pending(intent.key, SCOPE.environment)
        first = sqs.receive_message(
            QueueUrl=queue_url,
            WaitTimeSeconds=SQS_WAIT_SECONDS,
            VisibilityTimeout=0 if dead_url is None else 1,
        )["Messages"][0]
        if dead_url is None:
            _confirm_expiration(sqs, queue_url)
        else:
            _confirm_dead_letter(sqs, queue_url, dead_url, first["MessageId"])
        clock.advance(TIMING.published_timeout)
        _recover_due_intent(stores, outbox, clock, intent)
        replay = sqs.receive_message(QueueUrl=queue_url, WaitTimeSeconds=SQS_WAIT_SECONDS)[
            "Messages"
        ][0]
        expected = {
            "intentId": intent.attributes["intentId"],
            "issuerId": SCOPE.issuer_id,
            "resourceId": intent.attributes["resourceId"],
        }
        assert loads(replay["Body"]) == loads(first["Body"]) == expected
        _complete_once(
            stores.state, outbox, intent.key, StateKey(intent.key.partition_key, "HEADER")
        )


def _prepare_queue(
    sqs: "SQSClient", name: str, failure: str, cleanup: ExitStack
) -> tuple[str, str | None]:
    attributes: dict[QueueAttributeNameType, str] = {
        "MessageRetentionPeriod": str(RETENTION_SECONDS),
        "VisibilityTimeout": "1",
    }
    dead_url = None
    if failure == "dlq":
        dead_url = sqs.create_queue(QueueName=f"{name}-dlq")["QueueUrl"]
        cleanup.callback(sqs.delete_queue, QueueUrl=dead_url)
        redrive = sqs.get_queue_attributes(QueueUrl=dead_url, AttributeNames=["QueueArn"])
        attributes |= {
            "MessageRetentionPeriod": "300",
            "RedrivePolicy": dumps(
                {
                    "deadLetterTargetArn": redrive["Attributes"]["QueueArn"],
                    "maxReceiveCount": "1",
                }
            ),
        }
    queue_url = sqs.create_queue(QueueName=name, Attributes=attributes)["QueueUrl"]
    cleanup.callback(sqs.delete_queue, QueueUrl=queue_url)
    return queue_url, dead_url


def _recover_due_intent(
    stores: AcceptanceStores, outbox: OutboxPublisher, clock: MemoryClock, intent: StateItem
) -> None:
    identity = intent.attributes["intentId"]
    assert isinstance(identity, str)
    shard = due_shard(SCOPE.environment, identity)
    _await_due_projection(stores.state, shard, intent.key, epoch_ms(clock.now()))
    admissions = AdmissionReconciler(
        stores.state,
        stores.objects,
        clock,
        MemoryFaultInjector(),
        observer=RecordingTransitionObserver(),
    )
    reconciler = DueReconciler(stores.state, admissions, outbox, clock)
    assert reconciler.reconcile_shard(SCOPE.environment, shard) == (1, None)


def _await_due_projection(store: StateStore, shard: str, key: StateKey, until: int) -> None:
    def wait(deadline: float) -> None:
        if key in store.query_due(shard, until, None).keys:
            return
        if monotonic() >= deadline:
            pytest.fail("The unfinished intent did not appear in the due index")
        Event().wait(0.2)
        wait(deadline)

    wait(monotonic() + 15)


def _confirm_dead_letter(sqs: "SQSClient", source: str, dead: str, message_id: str) -> None:
    assert not sqs.receive_message(QueueUrl=source, WaitTimeSeconds=SQS_WAIT_SECONDS).get(
        "Messages"
    )
    (moved,) = sqs.receive_message(QueueUrl=dead, WaitTimeSeconds=SQS_WAIT_SECONDS)["Messages"]
    assert moved["MessageId"] == message_id


def _confirm_expiration(sqs: "SQSClient", source: str) -> None:
    def wait_empty(deadline: float) -> None:
        visible = sqs.receive_message(
            QueueUrl=source, WaitTimeSeconds=SQS_WAIT_SECONDS, VisibilityTimeout=0
        ).get("Messages")
        if not visible:
            return
        if monotonic() >= deadline:
            pytest.fail("The message remained available past the disposable queue retention")
        Event().wait(1)
        wait_empty(deadline)

    Event().wait(RETENTION_SECONDS + SQS_WAIT_SECONDS)
    wait_empty(monotonic() + 90)
    if sqs.receive_message(QueueUrl=source, WaitTimeSeconds=SQS_WAIT_SECONDS).get("Messages"):
        pytest.fail("The expired message became visible again")
