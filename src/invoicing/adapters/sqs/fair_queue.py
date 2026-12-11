import json

from invoicing.adapters.sqs.sqs_client import SqsClient
from invoicing.ports.messaging.intent_message import IntentMessage


class FairQueue:
    def __init__(self, client: "SqsClient", url: str) -> None:
        self._client = client
        self._url = url

    def publish(self, message: IntentMessage, *, delay_seconds: int = 0) -> None:
        self._client.send_message(
            QueueUrl=self._url,
            MessageGroupId=message.issuer_id,
            DelaySeconds=delay_seconds,
            MessageBody=json.dumps(
                {
                    "issuerId": message.issuer_id,
                    "intentId": message.intent_id,
                    "resourceId": message.resource_id,
                },
                separators=(",", ":"),
            ),
        )
