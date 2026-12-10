from collections import deque
from threading import Lock


class ScriptedResponses[Request, Response]:
    def __init__(self, responses: tuple[tuple[Request, Response], ...]) -> None:
        self._responses = deque(responses)
        self._lock = Lock()

    def consume(self, request: Request) -> Response:
        with self._lock:
            if not self._responses or self._responses[0][0] != request:
                raise AssertionError("Unexpected call to a scripted fake")
            return self._responses.popleft()[1]
