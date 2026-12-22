import os
from datetime import datetime, timedelta, timezone
from unicodedata import normalize

import boto3

ALARM_PROJECT = "ALARM_PROJECT"
ALARM_TOPIC = "ALARM_TOPIC"
_ECUADOR = timezone(timedelta(hours=-5))
_SUBJECT_LIMIT = 99


def compose(event: dict[str, object], project: str) -> tuple[str, str]:
    match event:
        case {
            "alarmData": {
                "alarmName": str(name),
                "state": {"timestamp": str(timestamp)},
                "configuration": {"description": str(description)},
            }
        }:
            title, happened, *guidance = description.splitlines()
            moment = datetime.fromisoformat(timestamp).astimezone(_ECUADOR)
            when = f"Cuándo: {moment:%d/%m/%Y, %H:%M} (hora de Ecuador)"
            body = "\n".join((title, "", happened, when, *guidance, "", f"Alarma: {name}"))
            return _ascii(f"{project}: {title}")[:_SUBJECT_LIMIT], body
        case _:
            raise ValueError("Unexpected alarm event")


def _ascii(text: str) -> str:
    return normalize("NFKD", text).encode("ascii", "ignore").decode()


def handler(event: dict[str, object], context: object) -> None:
    subject, body = compose(event, os.environ[ALARM_PROJECT])
    boto3.client("sns").publish(TopicArn=os.environ[ALARM_TOPIC], Subject=subject, Message=body)
