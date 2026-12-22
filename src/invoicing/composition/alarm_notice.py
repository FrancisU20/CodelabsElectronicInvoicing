import os
from pathlib import Path
from unicodedata import normalize

import boto3
from aws_lambda_powertools import Logger
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from invoicing.application.notices.alarm_notice import AlarmNotice
from invoicing.application.notices.alarm_origin import AlarmOrigin
from invoicing.application.notices.console_access import ConsoleAccess
from invoicing.application.notices.console_links import ConsoleLinks
from invoicing.application.notices.link_console import link_console
from invoicing.application.notices.link_costs import link_costs
from invoicing.application.notices.read_alarm import read_alarm
from invoicing.application.notices.read_budget import read_budget
from invoicing.application.notices.render_alarm import render_alarm
from invoicing.application.templates.email_template import EmailTemplate

ALARM_SYSTEM = "ALARM_SYSTEM"
ALARM_ENVIRONMENT = "ALARM_ENVIRONMENT"
ALARM_GATEWAY = "ALARM_GATEWAY"
ALARM_LOG_GROUPS = "ALARM_LOG_GROUPS"
ALARM_TOPIC = "ALARM_TOPIC"
ALARM_SENDER = "ALARM_SENDER"
ALARM_RECIPIENT = "ALARM_RECIPIENT"
_DESIGN = Path(__file__).with_suffix(".html")
_CLIENT = Config(connect_timeout=2, read_timeout=3, retries={"total_max_attempts": 1})
_SUBJECT_LIMIT = 99
LOGGER = Logger(service="invoicing")


def handler(event: dict[str, object], context: object) -> None:
    notice, links = _read(event, _console_access())
    origin = AlarmOrigin(os.environ[ALARM_SYSTEM], os.environ[ALARM_ENVIRONMENT])
    mail = render_alarm(notice, origin, links, _DESIGN.read_text(encoding="utf-8"))
    if not _sent(mail):
        _publish(mail)


def _read(event: dict[str, object], access: ConsoleAccess) -> tuple[AlarmNotice, ConsoleLinks]:
    match event:
        case {"Records": [{"Sns": {"Message": str(message), "Timestamp": str(timestamp)}}]}:
            return read_budget(message, timestamp), link_costs(access)
        case _:
            notice = read_alarm(event)
            return notice, link_console(notice, access)


def _console_access() -> ConsoleAccess:
    return ConsoleAccess(
        os.environ["AWS_REGION"],
        os.environ[ALARM_GATEWAY],
        tuple(os.environ[ALARM_LOG_GROUPS].split(",")),
    )


def _sent(mail: EmailTemplate) -> bool:
    try:
        boto3.client("sesv2", config=_CLIENT).send_email(
            FromEmailAddress=f"Alertas Codelabs <{os.environ[ALARM_SENDER]}>",
            Destination={"ToAddresses": [os.environ[ALARM_RECIPIENT]]},
            Content={
                "Simple": {
                    "Subject": {"Data": mail.subject, "Charset": "UTF-8"},
                    "Body": {
                        "Text": {"Data": mail.text, "Charset": "UTF-8"},
                        "Html": {"Data": mail.html, "Charset": "UTF-8"},
                    },
                }
            },
        )
    except (BotoCoreError, ClientError) as error:
        LOGGER.warning("Alarm mail not sent", extra={"failure": _failure(error)})
        return False
    return True


def _failure(error: BotoCoreError | ClientError) -> str:
    match error:
        case ClientError(response={"Error": {"Code": str(code)}}):
            return code
        case _:
            return type(error).__name__


def _publish(mail: EmailTemplate) -> None:
    subject = normalize("NFKD", mail.subject).encode("ascii", "ignore").decode()
    boto3.client("sns", config=_CLIENT).publish(
        TopicArn=os.environ[ALARM_TOPIC], Subject=subject[:_SUBJECT_LIMIT], Message=mail.text
    )
