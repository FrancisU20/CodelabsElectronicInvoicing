from typing import Protocol


class PresignClient(Protocol):
    def generate_presigned_url(
        self, ClientMethod: str, *, Params: dict[str, str], ExpiresIn: int
    ) -> str: ...
