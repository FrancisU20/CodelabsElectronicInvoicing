from dataclasses import dataclass

from invoicing.application.templates.template_channel import TemplateChannel


@dataclass(frozen=True, slots=True)
class TemplatePublication:
    channel: TemplateChannel
    revision: int
    expected_generation: int
    actor_id: str

    def __post_init__(self) -> None:
        if (
            type(self.revision) is not int
            or self.revision < 1
            or type(self.expected_generation) is not int
            or self.expected_generation < 0
            or not self.actor_id
        ):
            raise ValueError("Invalid template publication")
