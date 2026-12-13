from json import JSONDecodeError, dumps, loads
from typing import TYPE_CHECKING

from botocore.exceptions import ClientError, ConnectionClosedError, ReadTimeoutError

from invoicing.adapters.email.simulator_contract import ACCEPTED, DEV, SEND
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus

if TYPE_CHECKING:
    from mypy_boto3_lambda import LambdaClient


class SimulatedEmailSender:
    def __init__(self, client: "LambdaClient", function_arn: str, dev_account: str) -> None:
        expected = (
            f"arn:aws:lambda:{client.meta.region_name}:{dev_account}:"
            "function:invoicing-dev-email-simulator"
        )
        if function_arn != expected:
            raise ValueError("Expected the configured dev email simulator ARN")
        retries: object = getattr(client.meta.config, "retries", None)
        if not isinstance(retries, dict) or retries.get("total_max_attempts") != 1:
            raise ValueError("Disable SDK retries for simulated email submissions")
        self._client = client
        self._function_arn = function_arn

    def send(self, request: EmailSendRequest) -> EmailSendResult:
        payload = {
            "operation": SEND,
            "environment": DEV,
            "runId": request.recipient.partition(".")[0],
            "recipient": request.recipient,
            "deliveryAttemptId": request.delivery_attempt_id,
        }
        if request.permitted is not None and not request.permitted():
            return EmailSendResult(EmailSendStatus.SUPPRESSED)
        try:
            reply = self._client.invoke(
                FunctionName=self._function_arn,
                InvocationType="RequestResponse",
                Payload=dumps(payload).encode(),
            )
            with reply["Payload"] as stream:
                outcome: object = loads(stream.read())
        except (ConnectionClosedError, ReadTimeoutError, JSONDecodeError):
            return EmailSendResult(EmailSendStatus.UNCERTAIN)
        except ClientError as error:
            if error.response["ResponseMetadata"].get("HTTPStatusCode", 0) >= 500:
                return EmailSendResult(EmailSendStatus.UNCERTAIN)
            raise
        if (
            not reply.get("FunctionError")
            and isinstance(outcome, dict)
            and outcome.get("outcome") == ACCEPTED
        ):
            message_id = outcome.get("messageId")
            if isinstance(message_id, str) and message_id:
                return EmailSendResult(EmailSendStatus.ACCEPTED, message_id)
        return EmailSendResult(EmailSendStatus.UNCERTAIN)
