from io import BytesIO
from json import dumps

import boto3
import pytest
from botocore.config import Config
from botocore.response import StreamingBody
from botocore.stub import Stubber

from invoicing.adapters.email.simulated_email_sender import SimulatedEmailSender
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_result import EmailSendResult
from invoicing.ports.services.email_send_status import EmailSendStatus

ACCOUNT = "111111111111"
ARN = f"arn:aws:lambda:us-east-1:{ACCOUNT}:function:invoicing-dev-email-simulator"


@pytest.mark.arch("§10.1")
@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {"outcome": "ACCEPTED", "messageId": "message-1"},
            EmailSendResult(EmailSendStatus.ACCEPTED, "message-1"),
        ),
        ({"outcome": "SERVER_ERROR"}, EmailSendResult(EmailSendStatus.UNCERTAIN)),
    ],
)
def test_send_maps_simulator_outcome_through_email_port(
    payload: dict[str, str], expected: EmailSendResult
) -> None:
    client = boto3.client(
        "lambda",
        region_name="us-east-1",
        aws_access_key_id="synthetic-key",
        aws_secret_access_key="synthetic-secret",
        config=Config(retries={"total_max_attempts": 1}),
    )
    source = dumps(payload).encode()
    request = EmailSendRequest("attempt-1", "run.1@simulator.invalid", ())
    with Stubber(client) as stub:
        stub.add_response(
            "invoke",
            {"StatusCode": 200, "Payload": StreamingBody(BytesIO(source), len(source))},
            {
                "FunctionName": ARN,
                "InvocationType": "RequestResponse",
                "Payload": dumps(
                    {
                        "operation": "send",
                        "environment": "dev",
                        "runId": "run",
                        "recipient": request.recipient,
                        "deliveryAttemptId": request.delivery_attempt_id,
                    }
                ).encode(),
            },
        )
        assert SimulatedEmailSender(client, ARN, ACCOUNT).send(request) == expected
