import httpx
import pytest
from botocore.credentials import Credentials

from invoicing.adapters.sri_soap.dev_dispatcher_auth import DevDispatcherAuth

FAKE_URL = "https://synthetic.lambda-url.us-east-1.on.aws/"
SOAP_PAYLOAD = b"<Envelope/>"


@pytest.mark.arch("§1.1")
@pytest.mark.parametrize("host", ["cel.sri.gob.ec", "celcer.sri.gob.ec", "custom.sri.gob.ec"])
def test_dev_dispatcher_rejects_sri_hosts(host: str) -> None:
    credentials = Credentials("synthetic-key", "synthetic-secret")
    with pytest.raises(ValueError, match="configured Lambda URL"):
        DevDispatcherAuth(f"https://{host}/", "us-east-1", credentials)


@pytest.mark.arch("§1.1")
def test_dev_dispatcher_signs_only_the_configured_destination() -> None:
    credentials = Credentials("synthetic-key", "synthetic-secret")
    auth = DevDispatcherAuth(FAKE_URL, "us-east-1", credentials)

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"].startswith("AWS4-HMAC-SHA256 ")
        assert "/us-east-1/lambda/aws4_request" in request.headers["Authorization"]
        return httpx.Response(200)

    with httpx.Client(auth=auth, transport=httpx.MockTransport(respond)) as client:
        assert client.post(FAKE_URL, content=SOAP_PAYLOAD).status_code == 200
        with pytest.raises(ValueError, match="fixed dev destination"):
            client.post("https://other.lambda-url.us-east-1.on.aws/", content=SOAP_PAYLOAD)
