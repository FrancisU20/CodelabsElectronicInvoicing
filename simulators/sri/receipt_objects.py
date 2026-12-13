from typing import Protocol


class ReceiptObjects(Protocol):
    def put(self, key: str, content: bytes) -> str: ...

    def get(self, key: str, version: str) -> bytes | None: ...
