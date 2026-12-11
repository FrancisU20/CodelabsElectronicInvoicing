from typing import Protocol


class RideRenderer(Protocol):
    def render(self, signed_xml: bytes, *, authorization_number: str | None = None) -> bytes: ...
