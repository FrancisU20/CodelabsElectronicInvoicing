from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.signer_wire import decode_request, encode_xml
from invoicing.ports.services.xml_signer import XmlSigner


class SignerHandler:
    def __init__(self, signer: XmlSigner) -> None:
        self._signer = signer

    def handle(self, event: JsonValue) -> dict[str, JsonValue]:
        try:
            request = decode_request(event)
        except ValueError:
            return {"code": SigningErrorCode.INVALID_INVOICE}
        try:
            signed = self._signer.sign(request)
        except SigningError as error:
            return {"code": error.code}
        return {"signedXml": encode_xml(signed)}
