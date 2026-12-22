from collections.abc import Mapping
from json import dumps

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
from aws_cdk import aws_sqs as sqs
from constructs import Construct

from infra.alarm_mail import allow_alarm_mail, link_alarm_console
from infra.cost_notice import create_cost_notice
from infra.operations_topic import create_operations_topic, operations_email
from infra.pilot_api import create_pilot_api
from infra.stage2_alarms import create_alarms
from infra.stage2_functions import (
    ADMISSION_SWEEPER,
    BATCH_IMPORTER,
    RECONCILER_FANOUT,
    RIDE_WORKER,
    create_alarm_notifier,
    create_codelabs_mapper,
    create_functions,
    create_ride_generator,
    create_template_publisher,
)
from infra.stage2_mail import wire_brevo_reconciliation, wire_mail
from infra.stage2_permissions import (
    permit_data,
    permit_ride_evidence,
    permit_template_publisher,
    permit_template_reader,
)
from infra.stage2_queues import dead_letter_queue, wire_queues
from infra.stage2_target import Stage2Target
from infra.storage_kind import StorageKind
from invoicing.adapters.recovery.stage2_package import pending_intent_pattern
from invoicing.application.delivery.ride_request import RIDE_GENERATOR_ARN
from invoicing.application.feed.pending_feed import GROUP, PARTITION
from invoicing.application.restore.pilot_binding import PILOT_GENERATION, PILOT_IDENTITY, PILOT_RUN
from invoicing.application.templates.publisher_settings import PUBLISHER_ISSUER, PUBLISHER_ROLE
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.composition.dev_celcer import BULK_RECOVERY_GROUPS, CELCER_STREAM
from invoicing.composition.outbox import STREAM_METRIC_STATES
from invoicing.composition.production_pilot import PILOT_ISSUER, PILOT_STREAM, PUBLISHER_TENANT
from invoicing.composition.reconcile_group import FANOUT_SETTING
from invoicing.composition.rehearsal_events import QUEUE_VARIABLES
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.invoice_mapping_wire import (
    INVOICE_MAPPER_ARN,
    INVOICE_MAPPER_CLIENT,
    INVOICE_MAPPER_ISSUER,
)
from invoicing.ports.state.bulk_recovery_groups import GROUP_COUNT, BulkRecoveryGroups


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
        functions = create_functions(
            self,
            target.name,
            code,
            _variables(target),
            celcer_ses=target.celcer and target.settings.dev_celcer_delivery is not None,
        )
        permit_data(self, functions, target)
        if "custody" in functions:
            events.Rule(
                self,
                "CustodyWatch",
                schedule=events.Schedule.rate(Duration.minutes(5)),
                targets=[
                    targets.LambdaFunction(
                        functions["custody"],
                        event=events.RuleTargetInput.from_object({"operation": "custody-watch"}),
                    )
                ],
            )
        self._wire_ride_generator(target, functions["delivery-worker"], code)
        self._wire_template_publisher(target, code, functions["delivery-worker"])
        alarm_email = operations_email(self, target.settings.alarm_email)
        alarm_topic = create_operations_topic(
            self, target.name, target.foundation.storage_key, alarm_email
        )
        staging = target.foundation.buckets[StorageKind.STAGING]
        target.foundation.export_value(staging.bucket_name)
        if not target.production_pilot:
            functions["api"].add_environment("STAGING_BUCKET", staging.bucket_name)
        queues = wire_queues(self, target, functions)
        self._wire_publishers(functions, queues, target)
        self._wire_reconciler(functions, target)
        self._wire_sweep(functions[ADMISSION_SWEEPER], target)
        self._wire_simulators(functions, target)
        wire_mail(self, target, functions)
        if not target.celcer:
            wire_brevo_reconciliation(self, functions["brevo-reconciler"], target)
        api_id, managed_client = create_pilot_api(
            self,
            functions["api"],
            functions.get("email-events-ingress"),
            custody=functions.get("custody"),
            target=target,
        )
        self._wire_client_mapper(target, functions["api"], code, managed_client)
        if target.celcer or target.fiscal == FiscalEnvironment.PRODUCTION:
            notifier = create_alarm_notifier(self, target.name, code, alarm_topic)
            allow_alarm_mail(notifier, alarm_email)
            link_alarm_console(
                notifier,
                target.settings.alarm_portal,
                [
                    f"/aws/lambda/invoicing-{target.name}-{component}"
                    for component in (*functions, RIDE_WORKER.component)
                ],
            )
            create_cost_notice(self, target.name, notifier)
            if target.fiscal == FiscalEnvironment.PRODUCTION:
                create_alarms(
                    self,
                    target.name,
                    functions,
                    notifier,
                    api_id=api_id,
                    scheduled=target.interactive,
                )
        CfnOutput(self, "InitializeSeriesName", value=functions["initialize-series"].function_name)
        CfnOutput(
            self, "CloseRejectedCaseName", value=functions["close-rejected-case"].function_name
        )
        CfnOutput(
            self, "AdmissionActivatorName", value=functions["admission-activator"].function_name
        )
        CfnOutput(self, "SignerName", value=functions["signer"].function_name)

    def _wire_ride_generator(
        self, target: Stage2Target, delivery: lambda_.Function, code: lambda_.Code
    ) -> None:
        function = create_ride_generator(
            self,
            target.name,
            code,
            {
                "FISCAL_ENVIRONMENT": target.fiscal,
                "FISCAL_BUCKET": target.foundation.buckets[StorageKind.FISCAL].bucket_name,
            },
        )
        permit_ride_evidence(function, target.foundation)
        delivery.add_environment(RIDE_GENERATOR_ARN, function.function_arn)
        delivery.add_to_role_policy(
            iam.PolicyStatement(
                actions=["lambda:InvokeFunction"], resources=[function.function_arn]
            )
        )

    def _wire_template_publisher(
        self, target: Stage2Target, code: lambda_.Code, delivery: lambda_.Function
    ) -> None:
        pilot = target.production_pilot
        role = pilot.publisher_role if pilot else target.settings.dev_template_publisher_role_arn
        if not role or (not pilot and target.name != "dev" and not target.celcer):
            return
        issuer = pilot.issuer if pilot else target.settings.dev_codelabs_invoice_issuer
        if issuer is None or role.split(":")[4] != self.account:
            raise ValueError("The template publisher requires the dev issuer and a dev operator")
        function = create_template_publisher(
            self,
            code,
            {**_variables(target), PUBLISHER_ROLE: role, PUBLISHER_ISSUER: issuer},
        )
        if pilot:
            function.add_environment(PUBLISHER_TENANT, pilot.tenant)
        scope = TemplateScope(target.fiscal, issuer)
        permit_template_publisher(function, target, scope)
        if target.celcer or pilot:
            permit_template_reader(delivery, target, scope)
            delivery.add_environment(PUBLISHER_ISSUER, issuer)
        endpoint = function.add_function_url(auth_type=lambda_.FunctionUrlAuthType.AWS_IAM)
        if target.celcer or pilot:
            _allow_publisher_url(function, role, endpoint)
        CfnOutput(self, "TemplatePublisherUrl", value=endpoint.url)

    def _wire_client_mapper(
        self,
        target: Stage2Target,
        api: lambda_.Function,
        code: lambda_.Code,
        managed_client: str | None,
    ) -> None:
        issuer = target.settings.dev_codelabs_invoice_issuer
        if target.name != "dev" or issuer is None:
            return
        if managed_client is None:
            raise ValueError("The Codelabs invoice mapper requires the managed dev client")
        mapper = create_codelabs_mapper(self, code)
        api.add_environment(INVOICE_MAPPER_ARN, mapper.function_arn)
        api.add_environment(INVOICE_MAPPER_CLIENT, managed_client)
        api.add_environment(INVOICE_MAPPER_ISSUER, issuer)
        api.add_to_role_policy(
            iam.PolicyStatement(actions=["lambda:InvokeFunction"], resources=[mapper.function_arn])
        )

    def _wire_publishers(
        self,
        functions: dict[str, lambda_.Function],
        queues: dict[str, sqs.Queue],
        target: Stage2Target,
    ) -> None:
        publisher = functions["outbox-publisher"]
        if target.celcer or target.production_pilot:
            stream = target.table.table_stream_arn
            if not stream:
                raise ValueError("Missing table stream")
            publisher.add_environment(CELCER_STREAM if target.celcer else PILOT_STREAM, stream)
        failed = dead_letter_queue(self, "StreamFailures", f"invoicing-{target.name}-outbox-dlq")
        publisher.add_event_source(
            sources.DynamoEventSource(
                target.table,
                starting_position=lambda_.StartingPosition.TRIM_HORIZON,
                enabled=target.interactive,
                batch_size=10,
                filters=_publisher_filters() if target.celcer or target.production_pilot else None,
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

        _wire_redrive(functions, queues)

    def _wire_sweep(self, worker: lambda_.Function, target: Stage2Target) -> None:
        rule = events.Rule(
            self,
            "AdmissionSweep",
            rule_name=target.rule_name("admission-sweep"),
            enabled=target.active,
            schedule=events.Schedule.rate(Duration.days(1)),
        )
        rule.add_target(
            targets.LambdaFunction(worker, event=events.RuleTargetInput.from_object({}))
        )
        worker.add_to_role_policy(
            iam.PolicyStatement(
                actions=["lambda:InvokeFunction"],
                resources=[
                    self.format_arn(
                        service="lambda",
                        resource="function",
                        resource_name=f"invoicing-{target.name}-{ADMISSION_SWEEPER}",
                        arn_format=ArnFormat.COLON_RESOURCE_NAME,
                    )
                ],
            )
        )

    def _wire_reconciler(
        self, functions: dict[str, lambda_.Function], target: Stage2Target
    ) -> None:
        reconciler = functions["reconciler"]
        reconciler.add_environment(FANOUT_SETTING, str(RECONCILER_FANOUT))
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
            self, "ReconcilerFailures", f"invoicing-{target.name}-reconciler-dlq"
        )
        reconciler.configure_async_invoke(
            retry_attempts=2,
            max_event_age=Duration.minutes(5),
            on_failure=destinations.SqsDestination(failed),
        )
        events.Rule(
            self,
            "ReconcileDue",
            rule_name=target.rule_name("reconcile-due"),
            enabled=target.interactive,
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


def _publisher_filters() -> list[Mapping[str, str]]:
    group = {
        "PK": {"S": lambda_.FilterRule.begins_with(PARTITION)},
        "SK": {"S": lambda_.FilterRule.begins_with(GROUP)},
    }
    observed = {"S": sorted(STREAM_METRIC_STATES)}
    return [
        lambda_.FilterCriteria.filter(pending_intent_pattern()),
        lambda_.FilterCriteria.filter({"dynamodb": {"Keys": group}}),
        lambda_.FilterCriteria.filter({"dynamodb": {"NewImage": {"fiscalStatus": observed}}}),
        lambda_.FilterCriteria.filter({"dynamodb": {"NewImage": {"status": observed}}}),
    ]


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


def _wire_redrive(functions: dict[str, lambda_.Function], queues: dict[str, sqs.Queue]) -> None:
    functions[BATCH_IMPORTER].add_environment("IMPORT_QUEUE", queues[BATCH_IMPORTER].queue_url)
    functions["issue-bulk"].add_environment("BULK_QUEUE", queues["issue-bulk"].queue_url)
    tuple(
        functions[worker].add_to_role_policy(
            iam.PolicyStatement(actions=["sqs:SendMessage"], resources=[queues[worker].queue_arn])
        )
        for worker in ("issue-interactive", "issue-bulk", "authorization-poller", BATCH_IMPORTER)
    )


def _queue_configuration(
    function: lambda_.Function,
    queues: dict[str, sqs.Queue],
    *,
    publish: bool,
) -> None:
    if publish:
        _queue_target(function, queues[BATCH_IMPORTER], "IMPORT_QUEUE", publish=True)
        _queue_target(function, queues["issue-bulk"], "BULK_QUEUE", publish=True)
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


def _allow_publisher_url(
    function: lambda_.Function, role: str, endpoint: lambda_.FunctionUrl
) -> None:
    invoke_url = lambda_.CfnPermission(
        function,
        "PublishUrl",
        action="lambda:InvokeFunctionUrl",
        function_name=function.function_name,
        function_url_auth_type="AWS_IAM",
        principal=role,
    )
    invoke = lambda_.CfnPermission(
        function,
        "PublishViaUrl",
        action="lambda:InvokeFunction",
        function_name=function.function_name,
        invoked_via_function_url=True,
        principal=role,
    )
    invoke_url.node.add_dependency(endpoint)
    invoke.node.add_dependency(endpoint)


def _variables(target: Stage2Target) -> dict[str, str]:
    foundation = target.foundation
    groups = target.settings.dev_bulk_recovery_groups
    if target.celcer and groups.slots and RECONCILER_FANOUT != GROUP_COUNT:
        raise ValueError("Invalid bulk reconciliation fan-out")
    routing = {BULK_RECOVERY_GROUPS: dumps(groups.slots)} if target.celcer and groups.slots else {}
    if target.production_pilot:
        writer = target.production_pilot.writer
        routing[PILOT_GENERATION] = str(writer.generation)
        routing[PILOT_RUN] = writer.run_id
        routing[PILOT_IDENTITY] = writer.identity
        routing[BULK_RECOVERY_GROUPS] = dumps(
            BulkRecoveryGroups.for_pilot(target.production_pilot.issuer).slots
        )
    return {
        **routing,
        **({PILOT_ISSUER: target.production_pilot.issuer} if target.production_pilot else {}),
        "FISCAL_ENVIRONMENT": target.fiscal,
        "DEPLOYMENT_ENVIRONMENT": target.name,
        "DEPLOYMENT_ACCOUNT": foundation.account,
        "STATE_TABLE": target.table.table_name,
        "JOURNAL_BUCKET": foundation.buckets[StorageKind.JOURNAL].bucket_name,
        "FISCAL_BUCKET": foundation.buckets[StorageKind.FISCAL].bucket_name,
        "BREVO_CREDIT_CAPACITY": str(target.credit_capacity),
        "DELIVERY_RECIPIENTS_PER_DOCUMENT": str(target.settings.delivery_recipients_per_document),
        "DELIVERY_NOTICES_PER_DOCUMENT": str(target.settings.delivery_notices_per_document),
    }
