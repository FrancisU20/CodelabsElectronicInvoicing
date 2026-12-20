from collections.abc import Callable

import httpx
import pytest

from invoicing.adapters.sri_soap.soap_receiver import LIMITS, SoapReceiver
from invoicing.ports.services.environment_mismatch import EnvironmentMismatch
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.transport_failure import TransportFailure

ENDPOINT = "https://celcer.sri.gob.ec/comprobantes-electronicos-ws/RecepcionComprobantesOffline"
ENVIRONMENT = FiscalEnvironment.CERTIFICATION


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> Callable[..., httpx.Client]:
    def create(**options: object) -> httpx.Client:
        assert options["limits"] == LIMITS
        assert options["follow_redirects"] is False
        return httpx.Client(transport=httpx.MockTransport(handler))

    return create


@pytest.mark.arch("§5.1")
@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (httpx.ConnectError, ReceptionStatus.PRE_SEND_FAILURE),
        (httpx.ConnectTimeout, ReceptionStatus.PRE_SEND_FAILURE),
        (httpx.PoolTimeout, ReceptionStatus.PRE_SEND_FAILURE),
        (httpx.WriteError, ReceptionStatus.UNCERTAIN),
        (httpx.WriteTimeout, ReceptionStatus.UNCERTAIN),
        (httpx.ReadError, ReceptionStatus.UNCERTAIN),
        (httpx.ReadTimeout, ReceptionStatus.UNCERTAIN),
        (httpx.RemoteProtocolError, ReceptionStatus.UNCERTAIN),
        (503, ReceptionStatus.UNCERTAIN),
        (200, ReceptionStatus.UNCERTAIN),
    ],
)
def test_transport_failures_are_classified_by_whether_bytes_could_have_left(
    failure: type[httpx.TransportError] | int, status: ReceptionStatus
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if isinstance(failure, int):
            return httpx.Response(failure, content=b"fixture-invalid-soap")
        raise failure("fixture", request=request)

    receiver = SoapReceiver(ENVIRONMENT, ENDPOINT, client=_client(handle))

    result = receiver.receive(ENVIRONMENT, b"<factura/>")

    assert result.status == status
    assert result.transport_failure is not None


@pytest.mark.arch("§7.3")
def test_receiver_parses_soap_messages_and_uses_new_clients() -> None:
    seen: list[bytes] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(
            200,
            content=b"""
            <soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"
                          xmlns:rec="http://ec.gob.sri.ws.recepcion">
              <soap:Body><rec:validarComprobanteResponse><RespuestaRecepcionComprobante>
                <estado>DEVUELTA</estado><comprobantes><comprobante><mensajes><mensaje>
                  <identificador>35</identificador><mensaje>fixture</mensaje><tipo>ERROR</tipo>
                </mensaje></mensajes></comprobante></comprobantes>
              </RespuestaRecepcionComprobante></rec:validarComprobanteResponse></soap:Body>
            </soap:Envelope>
        """,
        )

    receiver = SoapReceiver(ENVIRONMENT, ENDPOINT, client=_client(handle))
    first = receiver.receive(ENVIRONMENT, b"<factura/>")
    second = receiver.receive(ENVIRONMENT, b"<factura/>")

    assert first == second
    assert first.status == ReceptionStatus.RETURNED
    assert first.codes == ("35",)
    assert first.messages[0].message == "fixture"
    assert len(seen) == 2 and seen[0] == seen[1]


@pytest.mark.arch("§5.1")
def test_reception_rejects_authentication_that_can_replay_body() -> None:
    with pytest.raises(EnvironmentMismatch, match="cannot replay"):
        SoapReceiver(ENVIRONMENT, ENDPOINT, auth=httpx.DigestAuth("issuer-test", "local-fixture"))


@pytest.mark.arch("§7.3")
@pytest.mark.parametrize(
    ("states", "sibling"),
    [
        ("<estado>RECIBIDA</estado><estado>DEVUELTA</estado>", ""),
        ("<estado>RECIBIDA</estado>", "<soap:Fault/>"),
        (
            "<estado>DEVUELTA</estado><comprobantes><comprobante><mensajes><mensaje>"
            "<identificador>35</identificador><identificador>70</identificador>"
            "</mensaje></mensajes></comprobante></comprobantes>",
            "",
        ),
    ],
)
def test_ambiguous_soap_receipt_is_uncertain(states: str, sibling: str) -> None:
    content = f"""
        <soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"
                      xmlns:rec="http://ec.gob.sri.ws.recepcion">
          <soap:Body><rec:validarComprobanteResponse><RespuestaRecepcionComprobante>
            {states}
          </RespuestaRecepcionComprobante></rec:validarComprobanteResponse>
          {sibling}</soap:Body>
        </soap:Envelope>
    """.encode()
    receiver = SoapReceiver(
        ENVIRONMENT, ENDPOINT, client=_client(lambda request: httpx.Response(200, content=content))
    )

    assert receiver.receive(ENVIRONMENT, b"<factura/>").status == ReceptionStatus.UNCERTAIN


@pytest.mark.arch("§5.1")
def test_receiver_opens_an_isolated_connection_per_call() -> None:
    seen: dict[str, object] = {}

    def create(**options: object) -> httpx.Client:
        seen.update(options)
        return httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(503)))

    SoapReceiver(ENVIRONMENT, ENDPOINT, client=create).receive(ENVIRONMENT, b"<factura/>")

    limits = seen["limits"]
    assert isinstance(limits, httpx.Limits) and limits.max_keepalive_connections == 0
    assert seen["trust_env"] is False


@pytest.mark.arch("§7.3")
def test_received_receipt_with_messages_is_uncertain() -> None:
    content = b"""
        <soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"
                      xmlns:rec="http://ec.gob.sri.ws.recepcion">
          <soap:Body><rec:validarComprobanteResponse><RespuestaRecepcionComprobante>
            <estado>RECIBIDA</estado><comprobantes><comprobante><mensajes><mensaje>
              <identificador>43</identificador></mensaje></mensajes></comprobante></comprobantes>
          </RespuestaRecepcionComprobante></rec:validarComprobanteResponse></soap:Body>
        </soap:Envelope>
    """
    receiver = SoapReceiver(
        ENVIRONMENT,
        ENDPOINT,
        client=lambda **options: httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, content=content))
        ),
    )

    assert receiver.receive(ENVIRONMENT, b"<factura/>").status == ReceptionStatus.UNCERTAIN


@pytest.mark.arch("§7.2")
@pytest.mark.parametrize(
    ("key", "extra", "field", "sibling"),
    [
        ("fixture", "", "", ""),
        ("other", "", "", ""),
        ("", "", "", ""),
        (
            "fixture",
            '<mensajes><mensaje xmlns="urn:x"><identificador>43</identificador>'
            "</mensaje></mensajes>",
            "",
            "",
        ),
        ("fixture", "", "<mensaje><identificador>43</identificador></mensaje>", ""),
        (
            "fixture",
            "",
            "",
            "<rec:RespuestaRecepcionComprobante><estado>RECIBIDA</estado>"
            "</rec:RespuestaRecepcionComprobante>",
        ),
    ],
)
def test_processing_receipt_requires_signed_access_key(
    key: str, extra: str, field: str, sibling: str
) -> None:
    content = f"""
        <soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"
                      xmlns:rec="http://ec.gob.sri.ws.recepcion">
          <soap:Body><rec:validarComprobanteResponse><RespuestaRecepcionComprobante>
            <estado>DEVUELTA</estado><comprobantes><comprobante>
              <claveAcceso>{key}</claveAcceso><mensajes><mensaje>
                <identificador>70</identificador>{field}
              </mensaje></mensajes>{extra}
            </comprobante></comprobantes>
          </RespuestaRecepcionComprobante>{sibling}</rec:validarComprobanteResponse></soap:Body>
        </soap:Envelope>
    """.encode()
    receiver = SoapReceiver(
        ENVIRONMENT, ENDPOINT, client=_client(lambda request: httpx.Response(200, content=content))
    )
    signed = (
        b"<factura><infoTributaria><claveAcceso>fixture</claveAcceso></infoTributaria></factura>"
    )
    receipt = receiver.receive(ENVIRONMENT, signed)
    verified = key == "fixture" and not any((extra, field, sibling))
    assert receipt.processing_key_verified is verified
    expected = ReceptionStatus.RETURNED if verified else ReceptionStatus.UNCERTAIN
    assert receipt.status == expected


@pytest.mark.arch("§8")
@pytest.mark.parametrize(("status", "isolated"), [(400, True), (429, False), (503, False)])
def test_reception_separates_request_errors_from_unavailability(
    status: int, isolated: bool
) -> None:
    client = _client(lambda request: httpx.Response(status))
    receipt = SoapReceiver(ENVIRONMENT, ENDPOINT, client=client).receive(ENVIRONMENT, b"<factura/>")
    assert receipt.client_error is isolated


@pytest.mark.arch("§8")
def test_unreadable_compressed_response_is_uncertain() -> None:
    def malformed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, headers={"Content-Encoding": "gzip"}, content=b"invalid gzip")

    receiver = SoapReceiver(ENVIRONMENT, ENDPOINT, client=_client(malformed))
    receipt = receiver.receive(ENVIRONMENT, b"<factura/>")
    assert receipt.status == ReceptionStatus.UNCERTAIN
    assert receipt.transport_failure == TransportFailure.INVALID_SOAP
