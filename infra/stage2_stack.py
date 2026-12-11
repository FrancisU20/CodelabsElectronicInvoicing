from aws_cdk import (
    ArnFormat,
    CfnOutput,
    CliCredentialsStackSynthesizer,
    Duration,
    Environment,
    Stack,
)
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_destinations as destinations
from aws_cdk import aws_lambda_event_sources as sources
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sqs as sqs
from constructs import Construct

from infra.operations_topic import create_operations_topic
from infra.pilot_api import create_pilot_api
from infra.stage2_alarms import create_alarms
from infra.stage2_functions import create_functions
from infra.stage2_mail import wire_brevo_reconciliation, wire_mail
from infra.stage2_permissions import permit_data
from infra.stage2_queues import dead_letter_queue, wire_queues
from infra.stage2_target import Stage2Target
from infra.storage_kind import StorageKind

QUEUE_VARIABLES = {
    "issue-interactive": "INTERACTIVE_QUEUE",
    "authorization-poller": "AUTHORIZATION_QUEUE",
    "delivery-worker": "DELIVERY_QUEUE",
}


class Stage2Stack(Stack):
    def __init__(self, scope: Construct, target: Stage2Target, code: lambda_.Code) -> None:
        name = f"invoicing-{target.name}-stage2"
        super().__init__(
            scope,
            name,
            stack_name=name,
            env=Environment(account=target.foundation.account, region=target.foundation.region),
            synthesizer=CliCredentialsStackSynthesizer(),
            termination_protection=True,
        )
        functions = create_functions(self, target.name, code, _variables(target))
        permit_data(self, functions, target.foundation, target.fiscal)
        alarm_topic = create_operations_topic(
            self, target.name, target.foundation.storage_key, target.settings.alarm_email
        )
        queues = wire_queues(
            self, target.name, functions, alarm_topic=alarm_topic, enabled=target.active
        )
        self._wire_publishers(functions, queues, target, alarm_topic)
        self._wire_reconciler(functions, target, alarm_topic)
        self._wire_simulators(functions, target)
        wire_mail(self, target.name, target.foundation, functions)
        wire_brevo_reconciliation(self, functions["brevo-reconciler"], target)
        create_pilot_api(
            self,
            functions["api"],
            functions["email-events-ingress"],
            environment=target.name,
            settings=target.settings,
            alarm_topic=alarm_topic,
        )
        create_alarms(
            self,
            target.name,
            functions,
            alarm_topic,
            brevo_capacity=target.settings.brevo_credit_capacity,
        )
        CfnOutput(self, "InitializeSeriesName", value=functions["initialize-series"].function_name)
        CfnOutput(
            self, "AdmissionActivatorName", value=functions["admission-activator"].function_name
        )
        CfnOutput(self, "SignerName", value=functions["signer"].function_name)

    def _wire_publishers(
        self,
        functions: dict[str, lambda_.Function],
        queues: dict[str, sqs.Queue],
        target: Stage2Target,
        alarm_topic: sns.ITopic,
    ) -> None:
        publisher = functions["outbox-publisher"]
        failed = dead_letter_queue(
            self, "StreamFailures", f"invoicing-{target.name}-outbox-dlq", alarm_topic
        )
        publisher.add_event_source(
            sources.DynamoEventSource(
                target.foundation.table,
                starting_position=lambda_.StartingPosition.TRIM_HORIZON,
                enabled=target.active,
                batch_size=10,
                retry_attempts=5,
                bisect_batch_on_error=True,
                report_batch_item_failures=True,
                on_failure=sources.SqsDlq(failed),
            )
        )
        publishers = {"outbox-publisher", "reconciler"}
        workers = publishers | {
            "issue-interactive",
            "issue-bulk",
            "authorization-poller",
            "delivery-worker",
        }
        tuple(
            map(
                lambda name: _queue_configuration(
                    functions[name], queues, publish=name in publishers
                ),
                sorted(workers),
            )
        )

    def _wire_reconciler(
        self, functions: dict[str, lambda_.Function], target: Stage2Target, alarm_topic: sns.ITopic
    ) -> None:
        reconciler = functions["reconciler"]
        activator = functions["admission-activator"]
        activator.grant_invoke(reconciler)
        reconciler.add_to_role_policy(
            iam.PolicyStatement(
                actions=["lambda:InvokeFunction"],
                resources=[
                    self.format_arn(
                        service="lambda",
                        resource="function",
                        resource_name=f"invoicing-{target.name}-reconciler",
                        arn_format=ArnFormat.COLON_RESOURCE_NAME,
                    )
                ],
            )
        )
        reconciler.add_environment("ADMISSION_ACTIVATOR_ARN", activator.function_arn)
        failed = dead_letter_queue(
            self, "ReconcilerFailures", f"invoicing-{target.name}-reconciler-dlq", alarm_topic
        )
        reconciler.configure_async_invoke(
            retry_attempts=2,
            max_event_age=Duration.minutes(5),
            on_failure=destinations.SqsDestination(failed),
        )
        events.Rule(
            self,
            "ReconcileDue",
            enabled=target.active,
            schedule=events.Schedule.rate(Duration.minutes(1)),
            targets=[
                targets.LambdaFunction(
                    reconciler,
                    event=events.RuleTargetInput.from_object({"scheduled": True}),
                    dead_letter_queue=failed,
                )
            ],
        )

    def _wire_simulators(
        self, functions: dict[str, lambda_.Function], target: Stage2Target
    ) -> None:
        simulator = target.simulator
        if simulator is not None:
            delivery = functions["delivery-worker"]
            simulator.email.grant_invoke(delivery)
            delivery.add_environment("EMAIL_SIMULATOR_ARN", simulator.email.function_arn)
        tuple(
            map(
                lambda worker: _soap_binding(functions[worker], worker, target),
                ("issue-interactive", "issue-bulk", "authorization-poller"),
            )
        )


def _soap_binding(function: lambda_.Function, component: str, target: Stage2Target) -> None:
    if component.startswith("issue-"):
        function.add_environment("DISPATCH_LANE", component)
    simulator = target.simulator
    if simulator is not None:
        function.add_environment("SRI_SIMULATOR_URL", simulator.soap_url)
        function.add_to_role_policy(
            iam.PolicyStatement(
                actions=["lambda:InvokeFunctionUrl"],
                resources=[simulator.sri.function_arn],
                conditions={"StringEquals": {"lambda:FunctionUrlAuthType": "AWS_IAM"}},
            )
        )
        function.add_to_role_policy(
            iam.PolicyStatement(
                actions=["lambda:InvokeFunction"],
                resources=[simulator.sri.function_arn],
                conditions={"Bool": {"lambda:InvokedViaFunctionUrl": "true"}},
            )
        )


def _queue_configuration(
    function: lambda_.Function,
    queues: dict[str, sqs.Queue],
    *,
    publish: bool,
) -> None:
    tuple(
        map(
            lambda pair: _queue_target(function, queues[pair[0]], pair[1], publish=publish),
            QUEUE_VARIABLES.items(),
        )
    )


def _queue_target(
    function: lambda_.Function, queue: sqs.Queue, variable: str, *, publish: bool
) -> None:
    function.add_environment(variable, queue.queue_url)
    if publish:
        queue.grant_send_messages(function)


def _variables(target: Stage2Target) -> dict[str, str]:
    foundation = target.foundation
    return {
        "FISCAL_ENVIRONMENT": target.fiscal,
        "DEPLOYMENT_ENVIRONMENT": target.name,
        "DEPLOYMENT_ACCOUNT": foundation.account,
        "STATE_TABLE": foundation.table.table_name,
        "JOURNAL_BUCKET": foundation.buckets[StorageKind.JOURNAL].bucket_name,
        "FISCAL_BUCKET": foundation.buckets[StorageKind.FISCAL].bucket_name,
        "BREVO_CREDIT_CAPACITY": str(target.settings.brevo_credit_capacity),
        "DELIVERY_RECIPIENTS_PER_DOCUMENT": str(target.settings.delivery_recipients_per_document),
        "DELIVERY_NOTICES_PER_DOCUMENT": str(target.settings.delivery_notices_per_document),
    }
