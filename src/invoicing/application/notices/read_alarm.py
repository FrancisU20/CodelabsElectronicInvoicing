from datetime import datetime, timedelta, timezone

from invoicing.application.notices.alarm_notice import AlarmNotice
from invoicing.application.notices.alarm_urgency import AlarmUrgency

ECUADOR = timezone(timedelta(hours=-5))
MAIL_NAMESPACE = "AWS/SES"


def read_alarm(event: dict[str, object]) -> AlarmNotice:
    match event:
        case {
            "alarmData": {
                "alarmName": str(name),
                "state": {"timestamp": str(timestamp)},
                "configuration": {"description": str(description), "metrics": list(metrics)},
            }
        }:
            title, happened, action, urgency = description.splitlines()
            return AlarmNotice(
                name,
                title,
                _content(happened),
                _content(action),
                AlarmUrgency(_content(urgency)),
                datetime.fromisoformat(timestamp).astimezone(ECUADOR),
                any(map(_measures_mail, metrics)),
            )
        case _:
            raise ValueError("Unexpected alarm event")


def _content(line: str) -> str:
    _, separator, content = line.partition(": ")
    if not separator:
        raise ValueError("Unexpected alarm description")
    return content


def _measures_mail(metric: object) -> bool:
    match metric:
        case {"metricStat": {"metric": {"namespace": str(namespace)}}}:
            return namespace == MAIL_NAMESPACE
        case _:
            return False
