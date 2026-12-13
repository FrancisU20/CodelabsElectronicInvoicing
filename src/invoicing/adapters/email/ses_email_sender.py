from typing import TYPE_CHECKING

from botocore.exceptions import BotoCoreError, ClientError

from invoicing.adapters.email.email_attachments import attachment
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.email_content import EmailContent
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

if TYPE_CHECKING:
    from mypy_boto3_sesv2 import SESV2Client
    from mypy_boto3_sesv2.type_defs import AttachmentTypeDef, BodyTypeDef


INVOICE_EMAIL_SUBJECT = "Comprobante electrónico"
INVOICE_EMAIL_TEXT = "Adjuntamos su comprobante electrónico."


class SesEmailSender:
    def __init__(
        self,
        client: "SESV2Client",
        objects: ObjectStore,
        sender: str,
        *,
        configuration_set: str,
        environment: FiscalEnvironment,
        subject: str = INVOICE_EMAIL_SUBJECT,
        subject_prefix: str = "",
    ) -> None:
        retries: object = getattr(client.meta.config, "retries", None)
        if not isinstance(retries, dict) or retries.get("total_max_attempts") != 1:
            raise ValueError("Disable SDK retries for email submissions")
        self._client = client
        self._objects = objects
        self._sender = sender
        self._configuration_set = configuration_set
        self._environment = environment
        self._subject = subject
        self._subject_prefix = subject_prefix

    def send(self, request: EmailSendRequest) -> EmailSendResult:
        attachments: list[AttachmentTypeDef] = [
            {"FileName": name, "RawContent": content, "ContentType": content_type}
            for reference in request.attachments
            for name, content, content_type in (attachment(self._objects, reference),)
        ]
        if request.permitted is not None and not request.permitted():
            return EmailSendResult(EmailSendStatus.SUPPRESSED)
        try:
            response = self._client.send_email(
                FromEmailAddress=self._sender,
                ConfigurationSetName=self._configuration_set,
                Destination={"ToAddresses": [request.recipient]},
                EmailTags=[
                    {"Name": "deliveryAttemptId", "Value": request.delivery_attempt_id},
                    {"Name": "environment", "Value": self._environment},
                ],
                Content={
                    "Simple": {
                        "Subject": {
                            "Data": self._subject_prefix
                            + (
                                request.content.subject
                                if request.content is not None
                                else self._subject
                            ),
                        },
                        "Body": _body(request.content),
                        "Attachments": attachments,
                    }
                },
            )
        except ClientError as error:
            code = error.response["ResponseMetadata"].get("HTTPStatusCode", 0)
            if code == 429:
                return EmailSendResult(EmailSendStatus.THROTTLED)
            return EmailSendResult(
                EmailSendStatus.REJECTED if 400 <= code < 500 else EmailSendStatus.UNCERTAIN
            )
        except BotoCoreError:
            return EmailSendResult(EmailSendStatus.UNCERTAIN)
        return EmailSendResult(EmailSendStatus.ACCEPTED, response["MessageId"])


def _body(content: EmailContent | None) -> "BodyTypeDef":
    if content is None:
        return {"Text": {"Data": INVOICE_EMAIL_TEXT}}
    return {
        "Text": {"Data": content.text, "Charset": "UTF-8"},
        "Html": {"Data": content.html, "Charset": "UTF-8"},
    }
