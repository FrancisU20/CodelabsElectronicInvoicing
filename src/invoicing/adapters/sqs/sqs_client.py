from typing import Protocol


class SqsClient(Protocol):
    def send_message(
        self, *, QueueUrl: str, MessageGroupId: str, DelaySeconds: int, MessageBody: str
    ) -> object: ...

    def change_message_visibility(
        self, *, QueueUrl: str, ReceiptHandle: str, VisibilityTimeout: int
    ) -> object: ...
