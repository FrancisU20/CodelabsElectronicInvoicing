from threading import Lock

from invoicing.ports.messaging.intent_message import IntentMessage


class MemoryQueue:
    def __init__(self) -> None:
        self._messages: list[IntentMessage] = []
        self._delays: list[int] = []
        self._lock = Lock()

    def publish(self, message: IntentMessage, *, delay_seconds: int = 0) -> None:
        with self._lock:
            self._messages.append(message)
            self._delays.append(delay_seconds)

    def messages(self) -> tuple[IntentMessage, ...]:
        with self._lock:
            return tuple(self._messages)

    def delays(self) -> tuple[int, ...]:
        with self._lock:
            return tuple(self._delays)
