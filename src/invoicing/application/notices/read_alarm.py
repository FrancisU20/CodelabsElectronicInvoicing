from datetime import datetime, timedelta, timezone

from invoicing.application.notices.alarm_notice import AlarmNotice
from invoicing.application.notices.alarm_urgency import AlarmUrgency

ECUADOR = timezone(timedelta(hours=-5))


def read_alarm(event: dict[str, object]) -> AlarmNotice:
    match event:
        case {
            "alarmData": {
                "alarmName": str(name),
                "state": {"timestamp": str(timestamp)},
                "configuration": {"description": str(description)},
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
            )
        case _:
            raise ValueError("Unexpected alarm event")


def _content(line: str) -> str:
    _, separator, content = line.partition(": ")
    if not separator:
        raise ValueError("Unexpected alarm description")
    return content
