from base64 import b64decode, b64encode

from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.signing_request import SigningRequest


def encode_request(request: SigningRequest) -> dict[str, JsonValue]:
    return {
        "documentId": request.document_id,
        "issuerId": request.issuer_id,
        "fiscalEnvironment": request.environment,
        "revision": request.revision,
        "unsignedXml": encode_xml(request.unsigned_xml),
    }


def decode_request(event: JsonValue) -> SigningRequest:
    match event:
        case {
            "documentId": str(document),
            "issuerId": str(issuer),
            "fiscalEnvironment": str(environment),
            "revision": int(revision),
            "unsignedXml": str(unsigned_xml),
        } if type(revision) is int and revision > 0 and document and issuer:
            return SigningRequest(
                document, issuer, FiscalEnvironment(environment), decode_xml(unsigned_xml), revision
            )
        case _:
            raise ValueError("Invalid signer request")


def encode_xml(content: bytes) -> str:
    return b64encode(content).decode("ascii")


def decode_xml(encoded: str) -> bytes:
    return b64decode(encoded, validate=True)
