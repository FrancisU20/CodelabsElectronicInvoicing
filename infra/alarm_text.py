from dataclasses import dataclass


@dataclass(frozen=True)
class AlarmText:
    title: str
    happened: str
    action: str
    urgency: str

    @property
    def description(self) -> str:
        return "\n".join(
            (
                self.title,
                f"Qué pasó: {self.happened}",
                f"Qué hacer: {self.action}",
                f"Urgencia: {self.urgency}",
            )
        )
