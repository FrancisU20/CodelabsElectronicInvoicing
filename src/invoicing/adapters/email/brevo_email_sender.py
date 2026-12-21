from base64 import b64encode

import httpx

from invoicing.adapters.email.email_attachments import attachment
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

BREVO_SEND_URL = "https://api.brevo.com/v3/smtp/email"


class BrevoEmailSender:
    def __init__(
        self,
        objects: ObjectStore,
        sender: str,
        environment: FiscalEnvironment,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._objects = objects
        self._sender = sender
        self._environment = environment
        self._key = api_key
        self._transport = transport

    def send(self, request: EmailSendRequest) -> EmailSendResult:
        identifiers = (
            f"deliveryAttemptId:{request.delivery_attempt_id}|environment:{self._environment}"
        )
        attachments = [
            {"name": name, "content": b64encode(content).decode("ascii")}
            for reference in request.attachments
            for name, content, _content_type in (attachment(self._objects, reference),)
        ]
        if request.permitted is not None and not request.permitted():
            return EmailSendResult(EmailSendStatus.SUPPRESSED)
        try:
            with httpx.Client(
                transport=self._transport,
                timeout=httpx.Timeout(20, connect=3),
                trust_env=False,
                follow_redirects=False,
            ) as client:
                response = client.post(
                    BREVO_SEND_URL,
                    headers={"api-key": self._key},
                    json={
                        "sender": {"email": self._sender},
                        "to": [{"email": request.recipient}],
                        **_message(request),
                        "headers": {"X-Mailin-custom": identifiers},
                        "attachment": attachments,
                    },
                )
        except httpx.RequestError:
            return EmailSendResult(EmailSendStatus.UNCERTAIN)
        if response.status_code == 429:
            return EmailSendResult(EmailSendStatus.THROTTLED)
        if not response.is_success:
            status = (
                EmailSendStatus.REJECTED
                if 400 <= response.status_code < 500
                else EmailSendStatus.UNCERTAIN
            )
            return EmailSendResult(status)
        return _result(response)


def _message(request: EmailSendRequest) -> dict[str, str]:
    content = request.content
    if content:
        return {
            "subject": content.subject,
            "textContent": content.text,
            "htmlContent": content.html,
        }
    return {
        "subject": "Comprobante electrónico",
        "textContent": "Adjuntamos su comprobante electrónico.",
    }


def _result(response: httpx.Response) -> EmailSendResult:
    try:
        value: object = response.json()
    except ValueError:
        return EmailSendResult(EmailSendStatus.UNCERTAIN)
    if (
        isinstance(value, dict)
        and isinstance(identifier := value.get("messageId"), str)
        and identifier
    ):
        return EmailSendResult(EmailSendStatus.ACCEPTED, identifier)
    return EmailSendResult(EmailSendStatus.UNCERTAIN)
