from collections.abc import Mapping

from aws_cdk import ArnFormat, Duration, Stack
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_ses as ses
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from constructs import Construct

from infra.foundation_stack import FoundationStack
from infra.production_pilot import ProductionPilot
from infra.stage2_permissions import parameter
from infra.stage2_target import Stage2Target
from invoicing.application.delivery.brevo_poll import POLL_EVENT
from invoicing.application.delivery.dev_ses_settings import (
    DEV_SES_CONFIGURATION_SET,
    DEV_SES_PROFILE,
    DevSesSettings,
)
from invoicing.composition.brevo_reconcile import API_KEY_SETTING
from invoicing.composition.production_pilot import (
    BREVO_PARAMETER,
    BREVO_SEND_KEY,
    SES_CONFIGURATION,
    SES_SENDER,
)

DEV_CONFIGURATION_NAME = "invoicing-dev-delivery"


def wire_mail(
    scope: Construct,
    target: Stage2Target,
    functions: Mapping[str, lambda_.Function],
) -> None:
    deployment, foundation = target.name, target.foundation
    prefix = f"/invoicing/{deployment}"
    parameter(functions["api"], foundation, "FEED_CURSOR_KEY", f"{prefix}/feed/hmac", secret=True)
    _mail_role(functions["delivery-worker"], foundation, prefix)
    _mail_role(functions["reconciler"], foundation, prefix)
    if target.celcer and target.settings.dev_celcer_delivery is None:
        return
    if target.production_pilot:
        parameter(
            functions["delivery-worker"], foundation, BREVO_SEND_KEY, BREVO_PARAMETER, secret=True
        )
    events = functions["email-events-ingress"]
    topic = _ses_topic(
        scope,
        target,
        functions["delivery-worker"],
    )
    topic.add_subscription(subscriptions.LambdaSubscription(events))
    events.configure_async_invoke(retry_attempts=2, max_event_age=Duration.hours(6))
    events.add_environment("SES_TOPIC_ARN", topic.topic_arn)
    _mail_role(events, foundation, prefix)
    if not target.celcer:
        parameter(
            events, foundation, "BREVO_WEBHOOK_KEY", f"{prefix}/email/brevo-webhook", secret=True
        )


def _ses_topic(scope: Construct, target: Stage2Target, worker: lambda_.Function) -> sns.Topic:
    stack = Stack.of(scope)
    topic = sns.Topic(
        scope, "SesNotifications", topic_name=f"invoicing-{target.name}-ses", enforce_ssl=True
    )
    settings = target.settings.dev_ses if target.name == "dev" else target.production_pilot
    source = {"aws:SourceAccount": stack.account}
    configuration_name = DEV_CONFIGURATION_NAME
    if target.celcer or target.production_pilot:
        settings = target.production_pilot or target.settings.dev_celcer_delivery
        configuration_name = f"invoicing-{target.name}-delivery"
    configuration_arn = _ses_arn(stack, "configuration-set", configuration_name)
    if settings is not None:
        source["aws:SourceArn"] = configuration_arn
    policy = topic.add_to_resource_policy(
        iam.PolicyStatement(
            principals=[iam.ServicePrincipal("ses.amazonaws.com")],
            actions=["sns:Publish"],
            resources=[topic.topic_arn],
            conditions={"StringEquals": source},
        )
    )
    if settings is not None:
        destination = _wire_ses(topic, worker, settings, configuration_name)
        if policy.policy_dependable is not None:
            destination.node.add_dependency(policy.policy_dependable)
    return topic


def _wire_ses(
    topic: sns.Topic,
    worker: lambda_.Function,
    settings: DevSesSettings | ProductionPilot,
    configuration_name: str,
) -> ses.CfnConfigurationSetEventDestination:
    configuration_arn = _ses_arn(Stack.of(topic), "configuration-set", configuration_name)
    configuration = ses.CfnConfigurationSet(topic, "DevDelivery", name=configuration_name)
    conditions: dict[str, dict[str, str | list[str]]] = {
        "StringEquals": {"ses:FromAddress": settings.sender}
    }
    if isinstance(settings, DevSesSettings):
        worker.add_environment(DEV_SES_PROFILE, settings.to_json())
        worker.add_environment(DEV_SES_CONFIGURATION_SET, configuration.ref)
        conditions["ForAllValues:StringEquals"] = {"ses:Recipients": settings.recipients()}
        conditions["Null"] = {"ses:Recipients": "false"}
        identity = settings.sender
    else:
        worker.add_environment(SES_SENDER, settings.sender)
        worker.add_environment(SES_CONFIGURATION, configuration.ref)
        identity = settings.sender.rpartition("@")[2]
    worker.add_to_role_policy(
        iam.PolicyStatement(
            actions=["ses:SendEmail"],
            resources=[_ses_arn(Stack.of(topic), "identity", identity), configuration_arn],
            conditions=conditions,
        )
    )
    return ses.CfnConfigurationSetEventDestination(
        topic,
        "DevDeliveryEvents",
        configuration_set_name=configuration.ref,
        event_destination=ses.CfnConfigurationSetEventDestination.EventDestinationProperty(
            enabled=True,
            name="mail-events",
            matching_event_types=["DELIVERY", "BOUNCE", "COMPLAINT", "DELIVERY_DELAY"],
            sns_destination=ses.CfnConfigurationSetEventDestination.SnsDestinationProperty(
                topic_arn=topic.topic_arn
            ),
        ),
    )


def _ses_arn(stack: Stack, kind: str, name: str) -> str:
    return stack.format_arn(
        service="ses",
        resource=kind,
        resource_name=name,
        arn_format=ArnFormat.SLASH_RESOURCE_NAME,
    )


def _mail_role(function: lambda_.Function, foundation: FoundationStack, prefix: str) -> None:
    function.add_environment("MAIL_DATA_KEY", foundation.storage_key.key_arn)
    parameter(
        function, foundation, "RECIPIENT_HMAC_KEY", f"{prefix}/email/recipient-hmac", secret=True
    )
    parameter(function, foundation, "EMAIL_CONTROL", f"{prefix}/email/control", secret=False)
    if function.node.id == "brevo-reconciler":
        return
    actions = (
        ["kms:Decrypt"] if "reconciler" in function.node.id else ["kms:Decrypt", "kms:Encrypt"]
    )
    function.add_to_role_policy(
        iam.PolicyStatement(
            actions=actions,
            resources=[foundation.storage_key.key_arn],
            conditions={"Null": {"kms:EncryptionContext:deliveryRequest": "false"}},
        )
    )


def wire_brevo_reconciliation(
    scope: Construct, function: lambda_.Function, target: Stage2Target
) -> None:
    parameter(
        function,
        target.foundation,
        API_KEY_SETTING,
        BREVO_PARAMETER
        if target.production_pilot
        else f"/invoicing/{target.name}/email/brevo-api-key",
        secret=True,
    )
    if target.production_pilot:
        _mail_role(function, target.foundation, f"/invoicing/{target.name}")
        events.Rule(
            scope,
            "ReconcileBrevoEvents",
            rule_name=target.rule_name("reconcile-brevo-events"),
            schedule=events.Schedule.rate(Duration.minutes(1)),
            targets=[
                targets.LambdaFunction(
                    function,
                    event=events.RuleTargetInput.from_object(POLL_EVENT),
                    retry_attempts=0,
                    max_event_age=Duration.minutes(1),
                )
            ],
        )
    function.configure_async_invoke(retry_attempts=0, max_event_age=Duration.minutes(15))
    events.Rule(
        scope,
        "ReconcileBrevoCredits",
        rule_name=target.rule_name("reconcile-brevo-credits"),
        enabled=target.name == "dev" or target.production_pilot is not None,
        schedule=events.Schedule.rate(Duration.hours(1)),
        targets=[
            targets.LambdaFunction(function, retry_attempts=0, max_event_age=Duration.minutes(15))
        ],
    )
