from threading import Lock

from invoicing.ports.messaging.intent_message import IntentMessage


class MemoryQueue:
    def __init__(self) -> None:
        self._messages: list[IntentMessage] = []
        self._lock = Lock()

    def publish(self, message: IntentMessage) -> None:
        with self._lock:
            self._messages.append(message)

    def messages(self) -> tuple[IntentMessage, ...]:
        with self._lock:
            return tuple(self._messages)
