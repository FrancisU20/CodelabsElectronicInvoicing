from collections.abc import Mapping

from aws_cdk import Duration, Stack
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from constructs import Construct

from infra.foundation_stack import FoundationStack
from infra.stage2_permissions import parameter
from infra.stage2_target import Stage2Target
from invoicing.composition.brevo_reconcile import API_KEY_SETTING


def wire_mail(
    scope: Construct,
    deployment: str,
    foundation: FoundationStack,
    functions: Mapping[str, lambda_.Function],
) -> None:
    stack = Stack.of(scope)
    events = functions["email-events-ingress"]
    topic = sns.Topic(
        scope, "SesNotifications", topic_name=f"invoicing-{deployment}-ses", enforce_ssl=True
    )
    topic.add_to_resource_policy(
        iam.PolicyStatement(
            principals=[iam.ServicePrincipal("ses.amazonaws.com")],
            actions=["sns:Publish"],
            resources=[topic.topic_arn],
            conditions={"StringEquals": {"aws:SourceAccount": stack.account}},
        )
    )
    topic.add_subscription(subscriptions.LambdaSubscription(events))
    events.configure_async_invoke(retry_attempts=2, max_event_age=Duration.hours(6))
    events.add_environment("SES_TOPIC_ARN", topic.topic_arn)
    prefix = f"/invoicing/{deployment}"
    parameter(events, foundation, "BREVO_WEBHOOK_KEY", f"{prefix}/email/brevo-webhook", secret=True)
    parameter(functions["api"], foundation, "FEED_CURSOR_KEY", f"{prefix}/feed/hmac", secret=True)
    tuple(
        map(
            lambda name: _mail_role(functions[name], foundation, prefix),
            ("delivery-worker", "email-events-ingress", "reconciler"),
        )
    )


def _mail_role(function: lambda_.Function, foundation: FoundationStack, prefix: str) -> None:
    function.add_environment("MAIL_DATA_KEY", foundation.storage_key.key_arn)
    parameter(
        function, foundation, "RECIPIENT_HMAC_KEY", f"{prefix}/email/recipient-hmac", secret=True
    )
    parameter(function, foundation, "EMAIL_CONTROL", f"{prefix}/email/control", secret=False)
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
        f"/invoicing/{target.name}/email/brevo-api-key",
        secret=True,
    )
    function.configure_async_invoke(retry_attempts=0, max_event_age=Duration.minutes(15))
    events.Rule(
        scope,
        "ReconcileBrevoCredits",
        enabled=target.name == "dev",
        schedule=events.Schedule.rate(Duration.hours(1)),
        targets=[
            targets.LambdaFunction(function, retry_attempts=0, max_event_age=Duration.minutes(15))
        ],
    )
