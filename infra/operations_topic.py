from aws_cdk import ArnFormat, CfnParameter, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_kms as kms
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions

from infra.stage2_settings import ALARM_EMAIL_PATTERN


def operations_email(stack: Stack, email: str | None) -> str:
    if email is not None:
        return email
    return CfnParameter(
        stack,
        "AlarmEmail",
        type="String",
        no_echo=True,
        allowed_pattern=ALARM_EMAIL_PATTERN,
    ).value_as_string


def create_operations_topic(stack: Stack, deployment: str, key: kms.IKey, email: str) -> sns.Topic:
    name = f"invoicing-{deployment}-alarms"
    topic = sns.Topic(stack, "OperationsAlarms", topic_name=name, master_key=key, enforce_ssl=True)
    topic.add_subscription(subscriptions.EmailSubscription(email))
    topic.add_to_resource_policy(
        iam.PolicyStatement(
            principals=[iam.ServicePrincipal("cloudwatch.amazonaws.com")],
            actions=["sns:Publish"],
            resources=[topic.topic_arn],
            conditions={
                "StringEquals": {"aws:SourceAccount": stack.account},
                "ArnLike": {
                    "aws:SourceArn": stack.format_arn(
                        service="cloudwatch",
                        resource="alarm",
                        resource_name="*",
                        arn_format=ArnFormat.COLON_RESOURCE_NAME,
                    )
                },
            },
        )
    )
    _allow_encryption(stack, key, name)
    return topic


def _allow_encryption(stack: Stack, key: kms.IKey, name: str) -> None:
    key.add_to_resource_policy(
        iam.PolicyStatement(
            principals=[
                iam.ServicePrincipal("cloudwatch.amazonaws.com"),
                iam.ServicePrincipal("sns.amazonaws.com"),
            ],
            actions=["kms:Decrypt", "kms:GenerateDataKey*"],
            resources=["*"],
            conditions={
                "StringEquals": {
                    "kms:EncryptionContext:aws:sns:topicArn": stack.format_arn(
                        service="sns",
                        resource=name,
                        arn_format=ArnFormat.NO_RESOURCE_NAME,
                    )
                }
            },
        )
    )
