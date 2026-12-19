import json
from hashlib import sha256

import pytest
from httpx import Client, MockTransport, Request, Response

from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.signer_wire import decode_xml, encode_xml
from tests.acceptance.test_credit_note import _note_payload
from tests.acceptance.test_custody import CustodyRig
from tests.acceptance.test_debit_note import NOTE
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_purchase_settlement import SETTLEMENT
from tests.acceptance.test_remission_guide import GUIDE
from tests.acceptance.test_sign_invoice import ISSUER, PAYLOAD
from tests.acceptance.test_withholding_schema import PAYLOAD as WITHHOLDING
from tools.signing_connector import SigningConnector

REFERENCE: dict[str, JsonValue] = {
    "numDocModificado": "001-001-000001042",
    "fechaEmisionDocSustento": "10/12/2026",
}
IDENTIFIER = "a" * 48


@pytest.mark.arch("§7.2 §9")
@pytest.mark.parametrize(
    "payload",
    [
        PAYLOAD,
        SETTLEMENT,
        {**_note_payload("source"), **REFERENCE},
        {**NOTE, **REFERENCE},
        GUIDE,
        WITHHOLDING,
    ],
    ids=["invoice", "settlement", "credit", "debit", "guide", "withholding"],
)
def test_connector_signs_only_expected_content_for_each_family(
    payload: dict[str, JsonValue],
) -> None:
    custody = CustodyRig()
    family = str(payload["documentType"])
    key = InvoiceNumber.read(SCOPE, payload, family).access_key("12345678")
    renderer = custody.rig.xml
    original = renderer.render(ISSUER, key, payload)
    digest = sha256(original).hexdigest()

    def transport(request: Request) -> Response:
        if request.method == "GET":
            return Response(200, json={"unsignedXml": encode_xml(original), "sha256": digest})
        envelope = json.loads(request.content)
        signed = decode_xml(envelope["signedXml"])
        assert envelope["sha256"] == sha256(signed).hexdigest()
        renderer.validate_signed(signed, key)
        return Response(200, json={"accepted": True})

    def sign(identifier: str, content: bytes) -> bytes:
        assert identifier == IDENTIFIER and content == original
        return renderer.sign(
            content, custody.private, custody.certificate, custody.series.clock.now()
        )

    with Client(base_url="https://synthetic.invalid", transport=MockTransport(transport)) as client:
        connector = SigningConnector(client, SCOPE, sign)
        with pytest.raises(ValueError):
            connector.process(IDENTIFIER, "0" * 64)
        connector.process(IDENTIFIER, digest)
