from collections.abc import Mapping

from aws_cdk import Duration
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cloudwatch_actions as actions
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_event_sources as sources
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sqs as sqs
from constructs import Construct

from infra.stage2_functions import BATCH_IMPORTER, BATCH_WINDOW_SECONDS, WORKERS
from infra.stage2_target import Stage2Target
from invoicing.application.admission.batch_envelope import MANIFEST_MAX_ROWS
from invoicing.composition.metrics import METRIC_NAMESPACE
from invoicing.composition.outbox import PUBLICATION_SECONDS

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
    *,
    alarm_topic: sns.ITopic,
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
            alarm_topic=alarm_topic,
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
    alarm_topic: sns.ITopic,
) -> sqs.Queue:
    name = f"invoicing-{deployment}-{label}"
    dlq = dead_letter_queue(scope, f"{label}-dlq", f"{name}-dlq", alarm_topic)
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
    if label == "issue-bulk":
        _monitor_bulk(scope, deployment, queue, alarm_topic)
    if label == BATCH_IMPORTER:
        oldest = queue.metric_approximate_age_of_oldest_message(
            statistic="Maximum", period=Duration.minutes(1)
        )
        age = oldest.create_alarm(
            scope,
            "ImportBacklog",
            threshold=timeout,
            evaluation_periods=1,
            comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
            treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
        )
        age.add_alarm_action(actions.SnsAction(alarm_topic))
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


def dead_letter_queue(
    scope: Construct, identifier: str, name: str, alarm_topic: sns.ITopic | None
) -> sqs.Queue:
    queue = sqs.Queue(
        scope,
        identifier,
        queue_name=name,
        encryption=sqs.QueueEncryption.SQS_MANAGED,
        enforce_ssl=True,
        retention_period=Duration.days(DLQ_RETENTION_DAYS),
    )
    alarm = queue.metric_approximate_number_of_messages_visible(statistic="Maximum").create_alarm(
        scope,
        f"{identifier}-alarm",
        threshold=1,
        evaluation_periods=1,
        comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
        treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
    )
    if alarm_topic is None:
        resource = alarm.node.default_child
        if not isinstance(resource, cloudwatch.CfnAlarm):
            raise ValueError("Missing isolated queue alarm")
        resource.alarm_name = name + "-visible"
        return queue
    alarm.add_alarm_action(actions.SnsAction(alarm_topic))
    return queue


def _monitor_bulk(scope: Construct, deployment: str, queue: sqs.Queue, topic: sns.ITopic) -> None:
    window = Duration.minutes(5)
    progress = cloudwatch.Metric(
        namespace=METRIC_NAMESPACE,
        metric_name="BulkFiscalProgress",
        dimensions_map={"Environment": deployment},
        period=window,
        statistic="Sum",
    )
    depth = queue.metric_approximate_number_of_messages_visible(statistic="Maximum", period=window)
    backlog_limit = 2 * MANIFEST_MAX_ROWS
    _monitor_backlog(scope, depth, backlog_limit, topic)
    pressure = cloudwatch.MathExpression(
        expression=f"IF(((depth > {backlog_limit}) AND (FILL(deleted, 0) < 2 * FILL(sent, 0))) OR "
        "((FILL(sent, 0) > 3 * FILL(deleted, 0)) AND (depth > 1000)) OR "
        f"((depth > 0) AND (age >= {PUBLICATION_SECONDS}) "
        "AND (FILL(progress, 0) < 1)), 1, 0)",
        using_metrics={
            "age": queue.metric_approximate_age_of_oldest_message(
                statistic="Maximum", period=window
            ),
            "depth": depth,
            "progress": progress,
            "sent": queue.metric_number_of_messages_sent(statistic="Sum", period=window),
            "deleted": queue.metric_number_of_messages_deleted(statistic="Sum", period=window),
        },
        period=window,
    )
    alarm = cloudwatch.Alarm(
        scope,
        "BulkPressure",
        metric=pressure,
        threshold=1,
        evaluation_periods=3,
        comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
        treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
    )
    alarm.add_alarm_action(actions.SnsAction(topic))


def _monitor_backlog(
    scope: Construct, depth: cloudwatch.Metric, backlog_limit: int, topic: sns.ITopic
) -> None:
    backlog = cloudwatch.Alarm(
        scope,
        "BulkBacklog",
        metric=depth,
        threshold=backlog_limit,
        evaluation_periods=3,
        comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_THRESHOLD,
        treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
    )
    backlog.add_alarm_action(actions.SnsAction(topic))
