from base64 import b64encode

import httpx
import pytest
from botocore.credentials import Credentials

from simulators.sri.dev_dispatcher import DevDispatcherAuth
from simulators.sri.scenario import Scenario
from simulators.sri.service import control
from simulators.sri.soap import AUTHORIZATION_PATH, RECEPTION_PATH, handle_soap
from tests.fakes.memory_simulator_store import MemorySimulatorStore

ACCESS_KEY = "1012202601000000000000110010010000000011234567819"
OTHER_KEY = "1012202601000000000000110010010000000021234567818"
FAKE_URL = "https://synthetic.lambda-url.us-east-1.on.aws/"
SOAP_ENVELOPE = '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
SOAP_END = "</s:Body></s:Envelope>"
pytestmark = pytest.mark.arch("§5.1")


def _invoice(environment: str = "1", key: str = ACCESS_KEY) -> bytes:
    invoice = (
        f"<factura><infoTributaria><ambiente>{environment}</ambiente><ruc>0000000000001</ruc>"
        f"<claveAcceso>{key}</claveAcceso></infoTributaria></factura>"
    )
    encoded = b64encode(invoice.encode()).decode()
    operation = (
        '<r:validarComprobante xmlns:r="http://ec.gob.sri.ws.recepcion">'
        f"<xml>{encoded}</xml></r:validarComprobante>"
    )
    return (SOAP_ENVELOPE + operation + SOAP_END).encode()


def _register(store: MemorySimulatorStore, scenario: Scenario, **fields: object) -> None:
    control(
        store,
        {
            "operation": "register_scenario",
            "accessKey": ACCESS_KEY,
            "scenario": scenario.value,
            **fields,
        },
    )


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        (Scenario.RESPONSE_LOST_AFTER_RECEIPT, b"<estado>AUTORIZADO</estado>"),
        (Scenario.TIMEOUT_BEFORE_RECEIPT, b"<numeroComprobantes>0</numeroComprobantes>"),
    ],
)
def test_authorization_after_read_timeout_distinguishes_persisted_receipt(
    scenario: Scenario, expected: bytes
) -> None:
    store = MemorySimulatorStore()
    _register(store, scenario)

    def respond(request: httpx.Request) -> httpx.Response:
        status, body, delay = handle_soap(store, request.url.path, request.content)
        if delay > 20_000:
            raise httpx.ReadTimeout("Synthetic read timeout", request=request)
        return httpx.Response(status, content=body)

    authorization = (
        '<a:autorizacionComprobante xmlns:a="http://ec.gob.sri.ws.autorizacion">'
        f"<claveAccesoComprobante>{ACCESS_KEY}</claveAccesoComprobante></a:autorizacionComprobante>"
    )
    with httpx.Client(transport=httpx.MockTransport(respond), base_url=FAKE_URL) as client:
        with pytest.raises(httpx.ReadTimeout):
            client.post(RECEPTION_PATH, content=_invoice())
        reply = client.post(AUTHORIZATION_PATH, content=SOAP_ENVELOPE + authorization + SOAP_END)
    assert expected in reply.content


def test_second_submission_of_same_key_is_returned_43() -> None:
    store = MemorySimulatorStore()
    assert b"RECIBIDA" in handle_soap(store, RECEPTION_PATH, _invoice())[1]
    _, body, _ = handle_soap(store, RECEPTION_PATH, _invoice())
    assert b"DEVUELTA" in body and b"<identificador>43</identificador>" in body


def test_simulator_rejects_production_environment() -> None:
    store = MemorySimulatorStore()
    status, body, _ = handle_soap(store, RECEPTION_PATH, _invoice(environment="2"))
    assert status == 500 and b"ENVIRONMENT_REJECTED" in body
    calls = control(store, {"operation": "calls", "accessKey": ACCESS_KEY})
    assert calls == {
        "count": 1,
        "calls": [
            {
                "operation": "validarComprobante",
                "accessKey": ACCESS_KEY,
                "outcome": "ENVIRONMENT_REJECTED",
            }
        ],
    }


def test_calls_are_counted_per_access_key() -> None:
    store = MemorySimulatorStore()
    handle_soap(store, RECEPTION_PATH, _invoice())
    handle_soap(store, RECEPTION_PATH, _invoice())
    handle_soap(store, RECEPTION_PATH, _invoice(key=OTHER_KEY))
    assert control(store, {"operation": "calls", "accessKey": ACCESS_KEY})["count"] == 2


@pytest.mark.parametrize(
    ("scenario", "code"), [(Scenario.RETURNED, "39"), (Scenario.PROCESSING, "70")]
)
def test_reception_returns_configured_fault_and_latency(scenario: Scenario, code: str) -> None:
    store = MemorySimulatorStore()
    _register(store, scenario, code="39", delayMs=250)
    _, body, delay = handle_soap(store, RECEPTION_PATH, _invoice())
    assert f"<identificador>{code}</identificador>".encode() in body and delay == 250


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
        assert client.post(FAKE_URL, content=_invoice()).status_code == 200
        with pytest.raises(ValueError, match="fixed dev destination"):
            client.post("https://other.lambda-url.us-east-1.on.aws/", content=_invoice())
