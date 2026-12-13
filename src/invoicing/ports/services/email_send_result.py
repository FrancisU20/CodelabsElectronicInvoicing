from dataclasses import dataclass

from invoicing.ports.services.email_send_status import EmailSendStatus


@dataclass(frozen=True, slots=True)
class EmailSendResult:
    status: EmailSendStatus
    provider_message_id: str | None = None
