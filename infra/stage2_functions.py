from collections.abc import Mapping
from re import fullmatch

from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_destinations as destinations
from aws_cdk import aws_logs as logs
from aws_cdk import aws_sns as sns
from constructs import Construct

from infra.worker_spec import WorkerSpec
from invoicing.composition.alarm_notice import ALARM_ENVIRONMENT, ALARM_SYSTEM, ALARM_TOPIC
from invoicing.composition.dev_celcer import DEV_CELCER
from invoicing.composition.import_halt import HALT_POSITION, HALT_SETTING
from invoicing.composition.production_pilot import PILOT_ISSUER, PRODUCTION

ADMISSION_SWEEPER = "admission-sweeper"
BATCH_IMPORTER = "batch-importer"
SELF_REDRIVING = frozenset(
    {
        "reconciler",
        BATCH_IMPORTER,
        ADMISSION_SWEEPER,
        "issue-interactive",
        "issue-bulk",
        "authorization-poller",
    }
)
IMPORT_TIMEOUT = 300
IMPORT_RESERVED = 2
DISPATCH_TIMEOUT = 60
BATCH_WINDOW_SECONDS = 0
DISPATCH_RESERVED_INTERACTIVE = 4
DISPATCH_RESERVED_BULK = 2
MAINTENANCE_TIMEOUT = 60
RECONCILER_FANOUT = 4
RECONCILER_RESERVED = RECONCILER_FANOUT + 2
CODELABS_MAPPER = WorkerSpec("client-codelabs", "codelabs_invoice_mapper.handler", 3)
RIDE_WORKER = WorkerSpec("ride-generator", "ride.handler", 12)
TEMPLATE_PUBLISHER = WorkerSpec("template-publisher", "template_publisher.handler", 20)
ENVIRONMENT_LABELS = {DEV_CELCER: "Desarrollo", PRODUCTION: "Producción"}
ALARM_NOTIFIER = WorkerSpec("alarm-notifier", "alarm_notice.handler", 25)
CUSTODY = WorkerSpec("custody", "custody.handler", 28)
WORKERS = (
    WorkerSpec(ADMISSION_SWEEPER, "admission_sweep.handler", 840, 1),
    WorkerSpec(BATCH_IMPORTER, "batch_import.handler", IMPORT_TIMEOUT, IMPORT_RESERVED),
    WorkerSpec("api", "api.handler", 28),
    WorkerSpec("signer", "signer.handler", 25),
    WorkerSpec("initialize-series", "initialize_series.handler", 20),
    WorkerSpec("close-rejected-case", "close_rejected_case.handler", 20),
    WorkerSpec("outbox-publisher", "outbox.handler", 30),
    WorkerSpec(
        "issue-interactive",
        "soap.dispatch_handler",
        DISPATCH_TIMEOUT,
        DISPATCH_RESERVED_INTERACTIVE,
    ),
    WorkerSpec("issue-bulk", "soap.dispatch_handler", DISPATCH_TIMEOUT, DISPATCH_RESERVED_BULK),
    WorkerSpec("authorization-poller", "soap.authorization_handler", 45, 4),
    WorkerSpec("delivery-worker", "mail.delivery_handler", 45, 2),
    WorkerSpec("email-events-ingress", "mail.events_handler", 28),
    WorkerSpec("brevo-reconciler", "brevo_reconcile.handler", 10),
    WorkerSpec("reactivate-issuer-mail", "reactivate_issuer_mail.handler", 10),
    WorkerSpec("reconciler", "reconcile.handler", MAINTENANCE_TIMEOUT, RECONCILER_RESERVED),
    WorkerSpec("admission-activator", "admission.handler", 25),
)


def create_functions(
    scope: Construct,
    deployment: str,
    code: lambda_.Code,
    variables: Mapping[str, str],
    *,
    celcer_ses: bool = False,
) -> dict[str, lambda_.Function]:
    if deployment == DEV_CELCER:
        excluded = {"brevo-reconciler", "reactivate-issuer-mail"}
        if not celcer_ses:
            excluded.add("email-events-ingress")
        return {
            spec.component: _function(scope, deployment, code, variables, spec=spec)
            for spec in (*WORKERS, CUSTODY)
            if spec.component not in excluded
        }
    if deployment == "rehearsal":
        return {
            spec.component: _function(scope, deployment, code, binding, spec=spec)
            for specs, binding in (
                ((*WORKERS, CUSTODY, TEMPLATE_PUBLISHER), variables),
                ((CODELABS_MAPPER, RIDE_WORKER), {}),
            )
            for spec in specs
        }
    functions = {
        spec.component: _function(scope, deployment, code, variables, spec=spec) for spec in WORKERS
    }

    custody = scope.node.try_get_context("invoicing:signingCustody")
    if custody not in (None, "dev"):
        raise ValueError("Signing custody requires an independently provisioned environment")
    if custody == deployment or (deployment == PRODUCTION and PILOT_ISSUER in variables):
        functions["custody"] = _function(scope, deployment, code, variables, spec=CUSTODY)
    run = scope.node.try_get_context("invoicing:loadRestartRun")
    if deployment == "dev" and run is not None:
        if not isinstance(run, str) or not fullmatch("[a-f0-9]{16}", run):
            raise ValueError("Invalid load restart run")
        functions[BATCH_IMPORTER].add_environment(HALT_SETTING, f"{run}:{HALT_POSITION}")
    return functions


def create_codelabs_mapper(scope: Construct, code: lambda_.Code) -> lambda_.Alias:
    worker = _function(scope, "dev", code, {}, spec=CODELABS_MAPPER)
    return lambda_.Alias(
        scope, "CodelabsMapperAlias", alias_name="active", version=worker.current_version
    )


def create_ride_generator(
    scope: Construct, deployment: str, code: lambda_.Code, variables: Mapping[str, str]
) -> lambda_.Function:
    return _function(scope, deployment, code, variables, spec=RIDE_WORKER)


def create_alarm_notifier(
    scope: Construct, deployment: str, code: lambda_.Code, topic: sns.ITopic
) -> lambda_.Function:
    notifier = _function(
        scope,
        deployment,
        code,
        {
            ALARM_SYSTEM: "Facturación electrónica",
            ALARM_ENVIRONMENT: ENVIRONMENT_LABELS[deployment],
            ALARM_TOPIC: topic.topic_arn,
        },
        spec=ALARM_NOTIFIER,
    )
    notifier.configure_async_invoke(on_failure=destinations.SnsDestination(topic))
    topic.grant_publish(notifier)
    return notifier


def create_template_publisher(
    scope: Construct, code: lambda_.Code, variables: Mapping[str, str]
) -> lambda_.Function:
    return _function(
        scope, variables["DEPLOYMENT_ENVIRONMENT"], code, variables, spec=TEMPLATE_PUBLISHER
    )


def _function(
    scope: Construct,
    deployment: str,
    code: lambda_.Code,
    variables: Mapping[str, str],
    *,
    spec: WorkerSpec,
) -> lambda_.Function:
    name = f"invoicing-{deployment}-{spec.component}"
    log = logs.LogGroup(
        scope,
        f"{spec.component}-logs",
        log_group_name=f"/aws/lambda/{name}",
        retention=logs.RetentionDays.ONE_WEEK,
        removal_policy=RemovalPolicy.RETAIN,
    )
    role = iam.Role(
        scope,
        f"{spec.component}-role",
        role_name=name,
        assumed_by=iam.ServicePrincipal("lambda.amazonaws.com"),
    )
    log.grant_write(role)
    return lambda_.Function(
        scope,
        spec.component,
        function_name=name,
        handler=f"invoicing.composition.{spec.entrypoint}",
        code=code,
        runtime=lambda_.Runtime.PYTHON_3_12,
        architecture=lambda_.Architecture.ARM_64,
        role=role,
        timeout=Duration.seconds(
            55
            if spec.component == "brevo-reconciler" and PILOT_ISSUER in variables
            else spec.timeout
        ),
        memory_size=512,
        log_group=log,
        reserved_concurrent_executions=0 if deployment == "rehearsal" else spec.reserved,
        environment=dict(variables),
        recursive_loop=lambda_.RecursiveLoop.ALLOW if spec.component in SELF_REDRIVING else None,
    )
