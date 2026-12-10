from typing import Protocol

from invoicing.ports.messaging.intent_message import IntentMessage


class Queue(Protocol):
    def publish(self, message: IntentMessage) -> None: ...
