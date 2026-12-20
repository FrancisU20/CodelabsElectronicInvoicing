import json
from io import BytesIO
from unittest.mock import Mock

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12

from invoicing.adapters.signing.lambda_xml_signer import LambdaXmlSigner
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.signer_wire import decode_request, encode_xml
from invoicing.ports.services.signing_request import SigningRequest
from tests.acceptance.test_credit_note import _note_payload
from tests.acceptance.test_custody import CustodyRig
from tests.acceptance.test_debit_note import NOTE
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_purchase_settlement import SETTLEMENT
from tests.acceptance.test_remission_guide import GUIDE
from tests.acceptance.test_sign_invoice import ISSUER, PAYLOAD
from tests.acceptance.test_withholding_schema import PAYLOAD as WITHHOLDING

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
def test_managed_signer_receives_only_the_expected_content_for_each_family(
    payload: dict[str, JsonValue],
) -> None:
    custody = CustodyRig()
    family = str(payload["documentType"])
    key = InvoiceNumber.read(SCOPE, payload, family).access_key("12345678")
    renderer = custody.rig.xml
    original = renderer.render(ISSUER, key, payload)
    request = SigningRequest(IDENTIFIER, SCOPE.issuer_id, SCOPE.environment, original, revision=1)
    material = custody.material
    identity = pkcs12.load_pkcs12(material.pkcs12, material.password)
    private, certificate = identity.key, identity.cert
    assert isinstance(private, rsa.RSAPrivateKey) and certificate is not None
    signed = renderer.sign(original, private, certificate.certificate, custody.series.clock.now())
    client = Mock()
    client.invoke.return_value = {
        "StatusCode": 200,
        "Payload": BytesIO(json.dumps({"signedXml": encode_xml(signed)}).encode()),
    }
    signer = LambdaXmlSigner(client, "managed-signer")
    received = signer.sign(request)
    client.invoke.assert_called_once()
    assert decode_request(json.loads(client.invoke.call_args.kwargs["Payload"])) == request
    assert received == signed
    renderer.validate_signed(received, key)
