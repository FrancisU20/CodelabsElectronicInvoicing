from collections.abc import Iterable

from aws_cdk import ArnFormat, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_

from infra.alarm_portal import AlarmPortal
from invoicing.composition.alarm_notice import (
    ALARM_GATEWAY,
    ALARM_LOG_GROUPS,
    ALARM_RECIPIENT,
    ALARM_SENDER,
)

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


def link_alarm_console(
    notifier: lambda_.Function, portal: AlarmPortal | None, log_groups: Iterable[str]
) -> None:
    gateway = portal.gateway(Stack.of(notifier).account) if portal else ""
    notifier.add_environment(ALARM_GATEWAY, gateway)
    notifier.add_environment(ALARM_LOG_GROUPS, ",".join(log_groups))
