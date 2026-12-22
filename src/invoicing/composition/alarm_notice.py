import os
from pathlib import Path
from unicodedata import normalize

import boto3
from aws_lambda_powertools import Logger
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from invoicing.application.notices.read_alarm import read_alarm
from invoicing.application.notices.render_alarm import render_alarm
from invoicing.application.templates.email_template import EmailTemplate

ALARM_PROJECT = "ALARM_PROJECT"
ALARM_TOPIC = "ALARM_TOPIC"
ALARM_SENDER = "ALARM_SENDER"
ALARM_RECIPIENT = "ALARM_RECIPIENT"
_DESIGN = Path(__file__).with_suffix(".html")
_CLIENT = Config(connect_timeout=2, read_timeout=3, retries={"total_max_attempts": 1})
_SUBJECT_LIMIT = 99
LOGGER = Logger(service="invoicing")


def handler(event: dict[str, object], context: object) -> None:
    notice = read_alarm(event)
    mail = render_alarm(notice, os.environ[ALARM_PROJECT], _DESIGN.read_text(encoding="utf-8"))
    if not _sent(mail) or notice.concerns_mail_service:
        _publish(mail)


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
