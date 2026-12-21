from datetime import datetime
from typing import Protocol


class SignatureValidation(Protocol):
    def expiration(self, der: bytes, now: datetime) -> int: ...
