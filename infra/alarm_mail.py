from aws_cdk import ArnFormat, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_

from invoicing.composition.alarm_notice import ALARM_RECIPIENT, ALARM_SENDER

SENDER_DOMAIN = "codelabsecuador.com"
SENDER = f"alerts@{SENDER_DOMAIN}"


def allow_alarm_mail(notifier: lambda_.Function, recipient: str) -> None:
    notifier.add_environment(ALARM_SENDER, SENDER)
    notifier.add_environment(ALARM_RECIPIENT, recipient)
    notifier.add_to_role_policy(
        iam.PolicyStatement(
            actions=["ses:SendEmail"],
            resources=[
                Stack.of(notifier).format_arn(
                    service="ses",
                    resource="identity",
                    resource_name=SENDER_DOMAIN,
                    arn_format=ArnFormat.SLASH_RESOURCE_NAME,
                )
            ],
            conditions={
                "StringEquals": {"ses:FromAddress": SENDER},
                "ForAllValues:StringEquals": {"ses:Recipients": [recipient]},
                "Null": {"ses:Recipients": "false"},
            },
        )
    )
