from collections.abc import Mapping
from dataclasses import dataclass

from invoicing.application.templates.email_template import EmailTemplate
from invoicing.application.templates.ride_template import RideTemplate
from invoicing.application.templates.template_channel import TemplateChannel
from invoicing.ports.state.state_value import StateValue


@dataclass(frozen=True, slots=True)
class TemplateRevision:
    number: int
    template: EmailTemplate | RideTemplate

    def __post_init__(self) -> None:
        if type(self.number) is not int or self.number < 1:
            raise ValueError("Invalid template version")

    @property
    def channel(self) -> TemplateChannel:
        if isinstance(self.template, EmailTemplate):
            return TemplateChannel.EMAIL
        return TemplateChannel.RIDE

    def attributes(self) -> dict[str, str]:
        match self.template:
            case EmailTemplate(subject, html, text):
                return {"subject": subject, "html": html, "text": text}
            case RideTemplate(accent, footer):
                return {"accent": accent, "footer": footer}

    @classmethod
    def read(
        cls, number: int, channel: TemplateChannel, attributes: Mapping[str, StateValue]
    ) -> "TemplateRevision":
        match channel, attributes:
            case TemplateChannel.EMAIL, {
                "subject": str(subject),
                "html": str(html),
                "text": str(text),
            }:
                return cls(number, EmailTemplate(subject, html, text))
            case TemplateChannel.RIDE, {"accent": str(accent), "footer": str(footer)}:
                return cls(number, RideTemplate(accent, footer))
            case _:
                raise ValueError("Invalid stored template")
