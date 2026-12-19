from collections.abc import Callable
from hashlib import sha256
from re import fullmatch

from httpx import Client

from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.domain.access_key import AccessKey
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.signer_wire import decode_xml, encode_xml


class SigningConnector:
    def __init__(
        self,
        client: Client,
        scope: AdmissionScope,
        authorize_and_sign: Callable[[str, bytes], bytes],
    ) -> None:
        if client.base_url.scheme != "https" or not fullmatch(
            "[A-Za-z0-9_-]{1,80}", scope.issuer_id
        ):
            raise ValueError("Invalid connector destination")
        self._client = client
        self._scope = scope
        self._sign = authorize_and_sign
        self._path = f"/v1/issuers/{scope.issuer_id}/signing-requests"

    def page(self, cursor: str | None = None) -> dict[str, JsonValue]:
        reply = self._client.get(
            self._path,
            params={"cursor": cursor} if cursor else {},
            follow_redirects=False,
            timeout=15,
        )
        reply.raise_for_status()
        page: JsonValue = reply.json()
        if not isinstance(page, dict) or not isinstance(page.get("requests"), list):
            raise ValueError("Invalid request page")
        return page

    def process(self, identifier: str, digest: str) -> None:
        if not fullmatch("[a-f0-9]{48}", identifier):
            raise ValueError("Invalid signing reference")
        path = f"{self._path}/{identifier}"
        reply = self._client.get(path, follow_redirects=False, timeout=15)
        reply.raise_for_status()
        match reply.json():
            case {"unsignedXml": str(encoded), "sha256": str(expected)} if digest == expected:
                original = decode_xml(encoded)
            case _:
                raise ValueError("Invalid signing reference")
        if sha256(original).hexdigest() != digest:
            raise ValueError("Unexpected signing content")
        root = parse_invoice(original)
        key = AccessKey.decode(root.findtext("infoTributaria/claveAcceso", default=""))
        if (
            key.issuer_tax_id != self._scope.issuer_ruc
            or key.fiscal_environment != self._scope.environment.sri_code
            or root.findtext("infoTributaria/ruc") != key.issuer_tax_id
            or root.findtext("infoTributaria/ambiente") != key.fiscal_environment
        ):
            raise ValueError("Signing scope mismatch")
        signed = self._sign(identifier, original)
        self.complete(identifier, signed)

    def complete(self, identifier: str, signed: bytes) -> None:
        if not fullmatch("[a-f0-9]{48}", identifier):
            raise ValueError("Invalid signing reference")
        reply = self._client.post(
            f"{self._path}/{identifier}/complete",
            json={"signedXml": encode_xml(signed), "sha256": sha256(signed).hexdigest()},
            follow_redirects=False,
            timeout=30,
        )
        reply.raise_for_status()
        if reply.json() != {"accepted": True}:
            raise ValueError("Unconfirmed signature")
