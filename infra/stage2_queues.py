from collections.abc import Mapping

from aws_cdk import Duration
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_event_sources as sources
from aws_cdk import aws_sqs as sqs
from constructs import Construct

from infra.stage2_functions import BATCH_IMPORTER, BATCH_WINDOW_SECONDS, WORKERS
from infra.stage2_target import Stage2Target

QUEUE_NAMES = (
    BATCH_IMPORTER,
    "issue-interactive",
    "issue-bulk",
    "authorization-poller",
    "delivery-worker",
)
DLQ_RETENTION_DAYS = 14
MAX_RECEIVES = 5


def wire_queues(
    scope: Construct,
    target: Stage2Target,
    functions: Mapping[str, lambda_.Function],
) -> dict[str, sqs.Queue]:
    return {
        spec.component: _queue(
            scope,
            target.name,
            functions[spec.component],
            label=spec.component,
            timeout=spec.timeout,
            concurrency=spec.reserved,
            enabled=target.interactive
            if spec.component in {"issue-interactive", "authorization-poller", "delivery-worker"}
            else target.active,
        )
        for spec in WORKERS
        if spec.component in QUEUE_NAMES
    }


def _queue(
    scope: Construct,
    deployment: str,
    function: lambda_.Function,
    *,
    label: str,
    timeout: int,
    concurrency: int | None,
    enabled: bool,
) -> sqs.Queue:
    name = f"invoicing-{deployment}-{label}"
    dlq = dead_letter_queue(scope, f"{label}-dlq", f"{name}-dlq")
    queue = work_queue(scope, label, timeout, dlq)
    function.add_event_source(
        sources.SqsEventSource(
            queue,
            enabled=enabled,
            batch_size=1,
            report_batch_item_failures=True,
            max_concurrency=concurrency,
            max_batching_window=Duration.seconds(BATCH_WINDOW_SECONDS),
        )
    )
    return queue


def work_queue(scope: Construct, label: str, timeout: int, dlq: sqs.Queue) -> sqs.Queue:
    failures = dlq.node.default_child
    if (
        not isinstance(failures, sqs.CfnQueue)
        or not failures.queue_name
        or not failures.queue_name.endswith(f"-{label}-dlq")
    ):
        raise ValueError("Expected a named dead letter queue")
    queue_name = failures.queue_name.removesuffix("-dlq")
    return sqs.Queue(
        scope,
        f"{label}-queue",
        queue_name=queue_name,
        encryption=sqs.QueueEncryption.SQS_MANAGED,
        enforce_ssl=True,
        fifo=False,
        retention_period=Duration.days(4),
        visibility_timeout=Duration.seconds(6 * timeout + BATCH_WINDOW_SECONDS),
        dead_letter_queue=sqs.DeadLetterQueue(queue=dlq, max_receive_count=MAX_RECEIVES),
    )


def dead_letter_queue(scope: Construct, identifier: str, name: str) -> sqs.Queue:
    return sqs.Queue(
        scope,
        identifier,
        queue_name=name,
        encryption=sqs.QueueEncryption.SQS_MANAGED,
        enforce_ssl=True,
        retention_period=Duration.days(DLQ_RETENTION_DAYS),
    )
