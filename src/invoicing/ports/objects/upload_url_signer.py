from typing import Protocol

IF_NONE_MATCH = "*"


class UploadUrlSigner(Protocol):
    def sign(self, key: str, expires_in: int) -> str: ...
