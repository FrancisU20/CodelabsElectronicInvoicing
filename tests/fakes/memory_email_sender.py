from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from tests.fakes.scripted_responses import ScriptedResponses


class MemoryEmailSender:
    def __init__(self, responses: tuple[tuple[EmailSendRequest, EmailSendResult], ...]) -> None:
        self._responses = ScriptedResponses(responses)

    def send(self, request: EmailSendRequest) -> EmailSendResult:
        return self._responses.consume(request)
