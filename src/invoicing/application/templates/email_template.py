from dataclasses import dataclass

EMAIL_TEMPLATE_MAX_BYTES = 64_000


@dataclass(frozen=True, slots=True)
class EmailTemplate:
    subject: str
    html: str
    text: str

    def __post_init__(self) -> None:
        if not self.subject.strip() or "\r" in self.subject or "\n" in self.subject:
            raise ValueError("Invalid template subject")
        if not self.html.strip() or not self.text.strip():
            raise ValueError("Email template requires both formats")
        if (
            sum(map(lambda value: len(value.encode()), (self.subject, self.html, self.text)))
            > EMAIL_TEMPLATE_MAX_BYTES
        ):
            raise ValueError("Email template exceeds the catalog limit")
