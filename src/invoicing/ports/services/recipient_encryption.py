from typing import Protocol


class RecipientEncryption(Protocol):
    def seal(self, recipient: str, binding: str) -> str: ...

    def open(self, sealed: str, binding: str) -> str: ...
