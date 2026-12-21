from base64 import b64encode
from collections.abc import Callable

import httpx
from lxml import etree

from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.adapters.sri_soap.dev_dispatcher_auth import DevDispatcherAuth
from invoicing.adapters.sri_soap.soap_protocol import (
    LIMITS as LIMITS,
)
from invoicing.adapters.sri_soap.soap_protocol import (
    SOAP,
    SRI_HOSTS,
    TIMEOUT,
    one_child,
    request_failure,
    scalar,
)
from invoicing.domain.dispatch.return_code import ReturnCode
from invoicing.ports.services.environment_mismatch import EnvironmentMismatch
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.services.sri_message import SriMessage
from invoicing.ports.services.sri_reception import SriReception
from invoicing.ports.services.transport_failure import TransportFailure

RECEPTION = "{http://ec.gob.sri.ws.recepcion}validarComprobante"
RECEPTION_PATH = "/comprobantes-electronicos-ws/RecepcionComprobantesOffline"
PRE_SEND_ERRORS = {
    httpx.ConnectError: TransportFailure.CONNECT_ERROR,
    httpx.ConnectTimeout: TransportFailure.CONNECT_TIMEOUT,
    httpx.PoolTimeout: TransportFailure.POOL_TIMEOUT,
}
AMBIGUOUS_ERRORS = {
    httpx.WriteError: TransportFailure.WRITE_ERROR,
    httpx.WriteTimeout: TransportFailure.WRITE_TIMEOUT,
    httpx.ReadError: TransportFailure.READ_ERROR,
    httpx.ReadTimeout: TransportFailure.READ_TIMEOUT,
    httpx.ProtocolError: TransportFailure.PROTOCOL_ERROR,
}


class SoapReceiver:
    def __init__(
        self,
        environment: FiscalEnvironment,
        endpoint: str,
        *,
        auth: httpx.Auth | None = None,
        client: Callable[..., httpx.Client] = httpx.Client,
    ) -> None:
        _check_destination(environment, endpoint, auth)
        self._environment = environment
        self._endpoint = endpoint
        self._auth = auth
        self._client = client

    def receive(self, environment: FiscalEnvironment, signed_xml: bytes) -> SriReception:
        if environment != self._environment:
            raise EnvironmentMismatch(
                "SRI receipt destination does not match the fiscal environment"
            )
        envelope = etree.Element(f"{SOAP}Envelope")
        body = etree.SubElement(envelope, f"{SOAP}Body")
        etree.SubElement(etree.SubElement(body, RECEPTION), "xml").text = b64encode(
            signed_xml
        ).decode("ascii")
        try:
            with self._client(
                timeout=TIMEOUT,
                limits=LIMITS,
                auth=self._auth,
                trust_env=False,
                follow_redirects=False,
            ) as client:
                response = client.post(
                    self._endpoint,
                    content=etree.tostring(envelope),
                    headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""'},
                )
        except httpx.DecodingError:
            return SriReception(
                ReceptionStatus.UNCERTAIN, transport_failure=TransportFailure.INVALID_SOAP
            )
        except httpx.TransportError as error:
            return _transport_result(error)
        if not response.is_success:
            return SriReception(
                ReceptionStatus.UNCERTAIN,
                response=response.content,
                transport_failure=TransportFailure.HTTP_STATUS,
                client_error=request_failure(response),
            )
        return _soap_result(response.content, signed_xml)


def _check_destination(
    environment: FiscalEnvironment, endpoint: str, auth: httpx.Auth | None
) -> None:
    url = httpx.URL(endpoint)
    dev = type(auth) is DevDispatcherAuth
    if auth is not None and not dev:
        raise EnvironmentMismatch("Receipt authentication cannot replay a request")
    if (
        url.scheme != "https"
        or url.port is not None
        or url.path != RECEPTION_PATH
        or url.userinfo
        or url.query
        or url.fragment
        or (dev and environment != FiscalEnvironment.CERTIFICATION)
        or (not dev and url.host != SRI_HOSTS[environment])
    ):
        raise EnvironmentMismatch("Invalid SRI receipt destination")


def _transport_result(error: httpx.TransportError) -> SriReception:
    cause = next(
        (value for kind, value in PRE_SEND_ERRORS.items() if isinstance(error, kind)), None
    )
    if cause is not None:
        return SriReception(ReceptionStatus.PRE_SEND_FAILURE, transport_failure=cause)
    cause = next(
        (value for kind, value in AMBIGUOUS_ERRORS.items() if isinstance(error, kind)),
        TransportFailure.UNKNOWN_TRANSPORT,
    )
    return SriReception(ReceptionStatus.UNCERTAIN, transport_failure=cause)


def _soap_result(content: bytes, signed_xml: bytes) -> SriReception:
    try:
        root = parse_invoice(content)
        if root.tag != f"{SOAP}Envelope":
            raise ValueError("Invalid SOAP envelope")
        body = one_child(root, f"{SOAP}Body")
        if len(body) != 1:
            raise ValueError("Ambiguous SOAP operation response")
        operation = one_child(body, f"{RECEPTION}Response")
        if len(operation) != 1:
            raise ValueError("Ambiguous SOAP operation result")
        receipt = one_child(operation, "RespuestaRecepcionComprobante")
        status = ReceptionStatus(scalar(receipt, "estado"))
        if status == ReceptionStatus.RECEIVED:
            if receipt.findall("comprobantes/comprobante/mensajes/mensaje"):
                raise ValueError("Receipt contains conflicting outcomes")
            return SriReception(status, response=content)
        if status == ReceptionStatus.RETURNED:
            messages = _receipt_messages(receipt)
            codes = tuple(message.identifier for message in messages)
            processing = all(code == ReturnCode.ACCESS_KEY_PROCESSING for code in codes)
            if processing:
                _verify_processing_key(receipt, signed_xml)
            return SriReception(
                status, codes, content, messages, processing_key_verified=processing
            )
    except (ValueError, etree.LxmlError):
        pass
    return SriReception(
        ReceptionStatus.UNCERTAIN, response=content, transport_failure=TransportFailure.INVALID_SOAP
    )


def _receipt_messages(receipt: etree._Element) -> tuple[SriMessage, ...]:
    invoices = receipt.findall("comprobantes/comprobante")
    collections = tuple(invoice.findall("mensajes/mensaje") for invoice in invoices)
    if not collections or not all(collections):
        raise ValueError("Missing receipt messages")
    messages = tuple(
        SriMessage(
            scalar(message, "identificador"),
            message.findtext("mensaje"),
            message.findtext("tipo"),
        )
        for collection in collections
        for message in collection
    )
    if not all(message.identifier for message in messages):
        raise ValueError("Missing receipt code")
    return messages


def _verify_processing_key(receipt: etree._Element, signed_xml: bytes) -> None:
    invoices = one_child(receipt, "comprobantes")
    invoice = one_child(invoices, "comprobante")
    messages = one_child(invoice, "mensajes")
    if len(invoices) != 1 or len(invoice) != 2 or len(receipt) != 2:
        raise ValueError("Ambiguous processing receipt")
    if not all(map(_processing_message, messages)):
        raise ValueError("Unexpected processing message")
    expected = scalar(one_child(parse_invoice(signed_xml), "infoTributaria"), "claveAcceso")
    if not expected or scalar(invoice, "claveAcceso") != expected:
        raise ValueError("Processing receipt belongs to another access key")


def _processing_message(message: etree._Element) -> bool:
    fields = {field.tag for field in message}
    return (
        message.tag == "mensaje"
        and len(fields) == len(message)
        and fields <= {"identificador", "mensaje", "tipo", "informacionAdicional"}
        and all(len(field) == 0 for field in message)
    )
