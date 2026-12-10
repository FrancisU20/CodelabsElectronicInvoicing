from typing import Protocol

from invoicing.ports.services.signing_request import SigningRequest


class XmlSigner(Protocol):
    def sign(self, request: SigningRequest) -> bytes: ...
