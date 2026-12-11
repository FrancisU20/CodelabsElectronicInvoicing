from base64 import b64encode
from dataclasses import replace
from xml.etree.ElementTree import fromstring

import httpx
import pytest

from simulators.sri.access_key import AccessKey
from simulators.sri.scenario import Scenario
from simulators.sri.service import control
from simulators.sri.soap import AUTHORIZATION_PATH, RECEPTION_PATH, handle_soap
from tests.fakes.memory_simulator_store import MemorySimulatorStore

ACCESS_KEY = "1012202601000000000000110010010000000011234567819"
OTHER_KEY = "1012202601000000000000110010010000000021234567818"
FAKE_URL = "https://synthetic.lambda-url.us-east-1.on.aws/"
SOAP_ENVELOPE = '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
SOAP_END = "</s:Body></s:Envelope>"
AUTHORIZATION_BODY = (
    SOAP_ENVELOPE + '<a:autorizacionComprobante xmlns:a="http://ec.gob.sri.ws.autorizacion">'
    f"<claveAccesoComprobante>{ACCESS_KEY}</claveAccesoComprobante></a:autorizacionComprobante>"
    + SOAP_END
).encode()
pytestmark = pytest.mark.arch("§5.1")


def _invoice(environment: str = "1", key: str = ACCESS_KEY) -> bytes:
    invoice = (
        f"<factura><infoTributaria><ambiente>{environment}</ambiente><ruc>0000000000001</ruc>"
        f"<claveAcceso>{key}</claveAcceso></infoTributaria></factura>"
    )
    return _reception_request(invoice.encode())


def _reception_request(invoice: bytes) -> bytes:
    encoded = b64encode(invoice).decode()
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
        status, body, delay = handle_soap(store, store, request.url.path, request.content)
        if delay > 20_000:
            raise httpx.ReadTimeout("Synthetic read timeout", request=request)
        return httpx.Response(status, content=body)

    with httpx.Client(transport=httpx.MockTransport(respond), base_url=FAKE_URL) as client:
        with pytest.raises(httpx.ReadTimeout):
            client.post(RECEPTION_PATH, content=_invoice())
        reply = client.post(AUTHORIZATION_PATH, content=AUTHORIZATION_BODY)
    assert expected in reply.content


def test_second_submission_of_same_key_is_returned_43() -> None:
    store = MemorySimulatorStore()
    assert b"RECIBIDA" in handle_soap(store, store, RECEPTION_PATH, _invoice())[1]
    _, body, _ = handle_soap(store, store, RECEPTION_PATH, _invoice())
    assert b"DEVUELTA" in body and b"<identificador>43</identificador>" in body


def test_simulator_rejects_production_environment() -> None:
    store = MemorySimulatorStore()
    status, body, _ = handle_soap(store, store, RECEPTION_PATH, _invoice(environment="2"))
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
    handle_soap(store, store, RECEPTION_PATH, _invoice())
    handle_soap(store, store, RECEPTION_PATH, _invoice())
    handle_soap(store, store, RECEPTION_PATH, _invoice(key=OTHER_KEY))
    assert control(store, {"operation": "calls", "accessKey": ACCESS_KEY})["count"] == 2


def test_reception_returns_configured_fault_and_latency() -> None:
    store = MemorySimulatorStore()
    _register(store, Scenario.RETURNED, code="39", delayMs=250)
    _, body, delay = handle_soap(store, store, RECEPTION_PATH, _invoice())
    assert b"<identificador>39</identificador>" in body and delay == 250
    assert (
        b"<numeroComprobantes>0</numeroComprobantes>"
        in handle_soap(store, store, AUTHORIZATION_PATH, AUTHORIZATION_BODY)[1]
    )


def test_processing_return_keeps_key_registered() -> None:
    store = MemorySimulatorStore()
    _register(store, Scenario.PROCESSING, delayMs=250)

    _, reception, delay = handle_soap(store, store, RECEPTION_PATH, _invoice())
    assert b"<identificador>70</identificador>" in reception and delay == 250
    assert (
        b"<estado>AUTORIZADO</estado>"
        in handle_soap(store, store, AUTHORIZATION_PATH, AUTHORIZATION_BODY)[1]
    )
    assert (
        b"<identificador>43</identificador>"
        in handle_soap(store, store, RECEPTION_PATH, _invoice())[1]
    )


def test_register_returned_rejects_processing_code() -> None:
    with pytest.raises(ValueError, match="Register PROCESSING"):
        _register(MemorySimulatorStore(), Scenario.RETURNED, code="70")


@pytest.mark.parametrize("tamper", [None, "versionId", "sha256", "content"])
def test_simulator_authorization_returns_the_exact_received_comprobante(
    tamper: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = MemorySimulatorStore()
    access = AccessKey(ACCESS_KEY)
    received = (
        f'<?xml version="1.0"?><factura><infoTributaria><ambiente>1</ambiente>'
        f"<ruc>{access.issuer}</ruc><claveAcceso>{ACCESS_KEY}</claveAcceso></infoTributaria>"
        '<ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#">'
        "<ds:SignatureValue>c3ludGhldGlj</ds:SignatureValue></ds:Signature>\r\n</factura>"
    ).encode()
    assert b"RECIBIDA" in handle_soap(store, store, RECEPTION_PATH, _reception_request(received))[1]
    receipt = store.read(access.partition, access.receipt_key)
    assert receipt is not None and set(receipt.attributes) == {"key", "versionId", "sha256"}
    if tamper == "content":
        monkeypatch.setattr(store, "get", lambda key, version: received + b" ")
    elif tamper is not None:
        store.write(replace(receipt, attributes={**receipt.attributes, tamper: "changed"}))

    _, response, _ = handle_soap(store, store, AUTHORIZATION_PATH, AUTHORIZATION_BODY)
    comprobante = fromstring(response).find(".//autorizacion/comprobante")
    if tamper is None:
        assert comprobante is not None and (comprobante.text or "").encode() == received
    else:
        assert b"<numeroComprobantes>0</numeroComprobantes>" in response
        assert comprobante is None
