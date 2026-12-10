from typing import Protocol


class EmailEventSink(Protocol):
    def emit(self, event: dict[str, object]) -> dict[str, object]: ...
