from re import compile

from invoicing.adapters.sqs.sqs_client import SqsClient

QUEUE_ARN = compile(r"arn:aws:sqs:([a-z0-9-]+):([0-9]{12}):([A-Za-z0-9_-]+(?:\.fifo)?)")


class SqsMessageVisibility:
    def __init__(self, client: SqsClient) -> None:
        self._client = client

    def postpone(self, source: str, receipt_handle: str, seconds: int) -> None:
        match = QUEUE_ARN.fullmatch(source)
        if match is None:
            raise ValueError("Expected an SQS queue ARN")
        region, account, queue = match.groups()
        self._client.change_message_visibility(
            QueueUrl=f"https://sqs.{region}.amazonaws.com/{account}/{queue}",
            ReceiptHandle=receipt_handle,
            VisibilityTimeout=seconds,
        )
