from dataclasses import dataclass
from datetime import datetime

from invoicing.application.notices.alarm_urgency import AlarmUrgency


@dataclass(frozen=True, slots=True)
class AlarmNotice:
    name: str
    title: str
    happened: str
    action: str
    urgency: AlarmUrgency
    moment: datetime
    concerns_mail_service: bool
