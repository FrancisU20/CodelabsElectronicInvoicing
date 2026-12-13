from typing import Protocol

from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult


class EmailSender(Protocol):
    def send(self, request: EmailSendRequest) -> EmailSendResult: ...
