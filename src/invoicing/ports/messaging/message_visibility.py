from typing import Protocol


class MessageVisibility(Protocol):
    def postpone(self, source: str, receipt_handle: str, seconds: int) -> None: ...
