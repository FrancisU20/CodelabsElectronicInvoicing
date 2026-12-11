from typing import Protocol

from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.invoice_issuer import InvoiceIssuer


class InvoiceXml(Protocol):
    def render(
        self, issuer: InvoiceIssuer, access_key: str, payload: dict[str, JsonValue]
    ) -> bytes: ...

    def validate(self, content: bytes) -> None: ...

    def validate_signed(self, content: bytes, access_key: str) -> None: ...
