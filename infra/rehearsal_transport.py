from uuid import UUID

from aws_cdk import App, CliCredentialsStackSynthesizer, RemovalPolicy, Stack
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_iam as iam
from aws_cdk import aws_sqs as sqs
from constructs import Construct

from infra.settings import Targets
from infra.stage2_functions import WORKERS
from infra.stage2_queues import QUEUE_NAMES, dead_letter_queue, work_queue
from infra.worker_spec import WorkerSpec
from invoicing.application.restore.rehearsal_binding import REHEARSAL_PREFIX

BLOCKED_ACTIONS = (
    "sqs:SendMessage",
    "sqs:ReceiveMessage",
    "sqs:DeleteMessage",
    "sqs:ChangeMessageVisibility",
    "sqs:PurgeQueue",
    "sqs:StartMessageMoveTask",
)


class RehearsalTransport(Stack):
    def __init__(self, app: App, targets: Targets, source: UUID, run: UUID) -> None:
        if not source.int or not run.int or source == run:
            raise ValueError("Expected a distinct recovery run")
        super().__init__(
            app,
            f"{REHEARSAL_PREFIX}transport-{run.hex}",
            env=targets.dev,
            synthesizer=CliCredentialsStackSynthesizer(),
            termination_protection=True,
        )
        self.prefix = f"{REHEARSAL_PREFIX}{run.hex}-"
        self.queues = {
            spec.component: self._channel(spec) for spec in WORKERS if spec.component in QUEUE_NAMES
        }
        self.stream_failures = self._failures("outbox")
        tuple(
            resource.apply_removal_policy(RemovalPolicy.RETAIN)
            for resource in self.node.find_all()
            if isinstance(resource, sqs.CfnQueuePolicy)
        )

    def _channel(self, spec: WorkerSpec) -> sqs.Queue:
        label = spec.component
        source = self.format_arn(service="sqs", resource=self.prefix + label)
        failures = self._failures(label, source)
        queue = work_queue(self, label, spec.timeout, failures)
        _seal(queue)
        return queue

    def _failures(self, label: str, source: str | None = None) -> sqs.Queue:
        suffix = f"{label}-dlq"
        queue = dead_letter_queue(self, suffix, self.prefix + suffix)
        _monitor(self, suffix, queue, self.prefix + suffix)
        _seal(queue, source)
        return queue


def _monitor(scope: Construct, identifier: str, queue: sqs.Queue, name: str) -> None:
    queue.metric_approximate_number_of_messages_visible(statistic="Maximum").create_alarm(
        scope,
        f"{identifier}-alarm",
        alarm_name=f"{name}-visible",
        threshold=1,
        evaluation_periods=1,
        comparison_operator=cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
        treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
    )


def _seal(queue: sqs.Queue, source: str | None = None) -> None:
    resource = queue.node.default_child
    if not isinstance(resource, sqs.CfnQueue):
        raise ValueError("Expected a rehearsal queue")
    resource.redrive_allow_policy = (
        {"redrivePermission": "byQueue", "sourceQueueArns": [source]}
        if source
        else {"redrivePermission": "denyAll"}
    )
    queue.apply_removal_policy(RemovalPolicy.RETAIN)
    queue.add_to_resource_policy(
        iam.PolicyStatement(
            effect=iam.Effect.DENY,
            principals=[iam.AnyPrincipal()],
            actions=list(BLOCKED_ACTIONS),
            resources=[queue.queue_arn],
        )
    )
