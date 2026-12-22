from collections.abc import Mapping
from html import escape
from string import Template

from invoicing.application.notices.alarm_notice import AlarmNotice
from invoicing.application.notices.alarm_origin import AlarmOrigin
from invoicing.application.notices.alarm_urgency import AlarmUrgency
from invoicing.application.notices.console_links import ConsoleLinks
from invoicing.application.templates.email_template import EmailTemplate

RESPONSES: Mapping[AlarmUrgency, tuple[str, str]] = {
    AlarmUrgency.MEDIUM: ("#F5C400", "Atiéndelo esta semana"),
    AlarmUrgency.HIGH: ("#F2700D", "Atiéndelo hoy"),
    AlarmUrgency.CRITICAL: ("#D92D20", "Atiéndelo ahora"),
}


def render_alarm(
    notice: AlarmNotice, origin: AlarmOrigin, links: ConsoleLinks, design: str
) -> EmailTemplate:
    accent, response = RESPONSES[notice.urgency]
    fields = {
        "system": origin.system,
        "environment": origin.environment,
        "accent": accent,
        "urgency": notice.urgency,
        "response": response,
        "title": notice.title,
        "happened": _sentence(notice.happened),
        "action": _sentence(notice.action),
        "review_url": links.review,
        "details_url": links.details,
        "details_label": links.details_label,
        "moment": _moment(notice),
        "reference": notice.name,
    }
    html = Template(design).substitute({key: escape(value) for key, value in fields.items()})
    return EmailTemplate(
        f"{origin.system}: {notice.title}", html, _plain_text(notice, origin, links)
    )


def _plain_text(notice: AlarmNotice, origin: AlarmOrigin, links: ConsoleLinks) -> str:
    return "\n".join(
        (
            notice.title,
            f"{origin.system}, {origin.environment}",
            "",
            f"Qué pasó: {notice.happened}",
            f"Cuándo: {_moment(notice)}, hora de Ecuador",
            f"Qué hacer: {notice.action}",
            f"Urgencia: {notice.urgency}",
            "",
            f"Revisar en AWS: {links.review}",
            f"Alarma: {notice.name}",
        )
    )


def _moment(notice: AlarmNotice) -> str:
    return f"{notice.moment:%d/%m/%Y, %H:%M}"


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]
