from invoicing.ports.services.signing_request import SigningRequest
from tests.fakes.scripted_responses import ScriptedResponses


class MemoryXmlSigner:
    def __init__(self, signatures: tuple[tuple[SigningRequest, bytes], ...]) -> None:
        self._signatures = ScriptedResponses(signatures)

    def sign(self, request: SigningRequest) -> bytes:
        return self._signatures.consume(request)
