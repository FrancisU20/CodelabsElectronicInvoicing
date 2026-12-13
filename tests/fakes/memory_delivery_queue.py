from collections import deque

from invoicing.ports.messaging.intent_message import IntentMessage
from tests.fakes.memory_queue import MemoryQueue


class MemoryDeliveryQueue(MemoryQueue):
    def __init__(self) -> None:
        super().__init__()
        self._available: deque[IntentMessage] = deque()
        self._dead_letters: list[IntentMessage] = []

    def publish(self, message: IntentMessage, *, delay_seconds: int = 0) -> None:
        super().publish(message, delay_seconds=delay_seconds)
        self._available.append(message)

    def receive(self) -> IntentMessage:
        return self._available.popleft()

    def expire(self) -> None:
        self._available.popleft()

    def dead_letter(self) -> None:
        self._dead_letters.append(self._available.popleft())

    def dead_letters(self) -> tuple[IntentMessage, ...]:
        return tuple(self._dead_letters)
