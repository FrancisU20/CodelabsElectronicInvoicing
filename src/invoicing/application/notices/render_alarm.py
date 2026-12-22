from collections.abc import Mapping
from html import escape
from string import Template

from invoicing.application.notices.alarm_notice import AlarmNotice
from invoicing.application.notices.alarm_urgency import AlarmUrgency
from invoicing.application.templates.email_template import EmailTemplate

ACCENTS: Mapping[AlarmUrgency, tuple[str, str]] = {
    AlarmUrgency.MEDIUM: ("#3F37C9", "#EEEDFC"),
    AlarmUrgency.HIGH: ("#B54708", "#FFF4E5"),
    AlarmUrgency.CRITICAL: ("#B42318", "#FEF0EE"),
}


def render_alarm(notice: AlarmNotice, project: str, design: str) -> EmailTemplate:
    accent, tint = ACCENTS[notice.urgency]
    moment = f"{notice.moment:%d/%m/%Y, %H:%M} (hora de Ecuador)"
    fields = {
        "accent": accent,
        "tint": tint,
        "title": notice.title,
        "happened": _sentence(notice.happened),
        "action": _sentence(notice.action),
        "urgency": notice.urgency,
        "moment": moment,
        "project": project,
        "name": notice.name,
    }
    text = "\n".join(
        (
            notice.title,
            "",
            f"Qué pasó: {notice.happened}",
            f"Cuándo: {moment}",
            f"Qué hacer: {notice.action}",
            f"Urgencia: {notice.urgency}",
            "",
            f"Alarma: {notice.name}",
        )
    )
    html = Template(design).substitute({key: escape(value) for key, value in fields.items()})
    return EmailTemplate(f"{project}: {notice.title}", html, text)


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]
