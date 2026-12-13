import io
import json
from unittest.mock import Mock

import pytest

from invoicing.adapters.signing.lambda_xml_signer import LambdaXmlSigner
from invoicing.handlers.signer_handler import SignerHandler
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.signing_request import SigningRequest
from tests.fakes.memory_xml_signer import MemoryXmlSigner

SIGNER_FUNCTION = "arn:aws:lambda:us-east-1:111111111111:function:invoice-signer-test"


@pytest.mark.arch("§3")
def test_worker_invokes_the_signer_through_its_serialized_function_boundary() -> None:
    request = SigningRequest(
        "doc-test", "issuer-test", FiscalEnvironment.CERTIFICATION, b"<test/>", revision=1
    )
    signed = b"<test>fixture-signature</test>"
    handler = SignerHandler(MemoryXmlSigner(((request, signed),)))
    client = Mock()

    def invoke(*, FunctionName: str, InvocationType: str, Payload: bytes) -> dict[str, object]:
        assert FunctionName == SIGNER_FUNCTION and InvocationType == "RequestResponse"
        reply = handler.handle(json.loads(Payload))
        return {"StatusCode": 200, "Payload": io.BytesIO(json.dumps(reply).encode("utf-8"))}

    client.invoke.side_effect = invoke

    assert LambdaXmlSigner(client, SIGNER_FUNCTION).sign(request) == signed
