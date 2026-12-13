from base64 import b64decode
from binascii import Error as Base64Error
from logging import getLogger
from xml.etree import ElementTree as xml

from simulators.simulator_store import SimulatorStore
from simulators.sri.access_key import TEST_ENVIRONMENT, AccessKey
from simulators.sri.receipt_objects import ReceiptObjects
from simulators.sri.reply import Reply
from simulators.sri.service import AUTHORIZATION, RECEPTION, dispatch

SOAP = "{http://schemas.xmlsoap.org/soap/envelope/}"
RECEPTION_NS = "{http://ec.gob.sri.ws.recepcion}"
AUTHORIZATION_NS = "{http://ec.gob.sri.ws.autorizacion}"
RECEPTION_PATH = "/comprobantes-electronicos-ws/RecepcionComprobantesOffline"
AUTHORIZATION_PATH = "/comprobantes-electronicos-ws/AutorizacionComprobantesOffline"
MAX_ENVELOPE_BYTES = 5_000_000
LOGGER = getLogger(__name__)


def handle_soap(
    store: SimulatorStore, objects: ReceiptObjects, path: str, payload: bytes
) -> tuple[int, bytes, int]:
    try:
        operation, key, environment, signed_xml = _request(path, payload)
        reply = dispatch(
            store, objects, operation, key, environment=environment, signed_xml=signed_xml
        )
    except (ValueError, xml.ParseError, Base64Error):
        return 500, _fault("INVALID_REQUEST"), 0
    if reply.status == "ENVIRONMENT_REJECTED":
        return 500, _fault(reply.status), 0
    if reply.status == "TIMEOUT_BEFORE_RECEIPT":
        return 504, _fault("NO_RECEIPT"), reply.delay_ms
    if reply.status == "RESPONSE_LOST_AFTER_RECEIPT":
        return 504, _fault("RESPONSE_LOST"), reply.delay_ms
    response = _reception(reply) if operation == RECEPTION else _authorization(reply, key.value)
    return 200, response, reply.delay_ms


def _parse(payload: bytes) -> xml.Element:
    if len(payload) > MAX_ENVELOPE_BYTES:
        raise ValueError("XML exceeds the simulator input limit")
    content = payload.decode("utf-8-sig")
    if "<!DOCTYPE" in content or "<!ENTITY" in content:
        raise ValueError("XML document types are not supported")
    return xml.fromstring(content)


def _request(path: str, payload: bytes) -> tuple[str, AccessKey, str, bytes | None]:
    envelope = _parse(payload)
    body = envelope.find(f"{SOAP}Body") if envelope.tag == f"{SOAP}Envelope" else None
    if body is None or len(body) != 1:
        raise ValueError("Expected one SOAP operation")
    operation = body[0]
    if path == AUTHORIZATION_PATH and operation.tag == f"{AUTHORIZATION_NS}{AUTHORIZATION}":
        key = AccessKey(operation.findtext("claveAccesoComprobante", ""))
        return AUTHORIZATION, key, key.environment, None
    if path != RECEPTION_PATH or operation.tag != f"{RECEPTION_NS}{RECEPTION}":
        raise ValueError("Unsupported SOAP operation")
    content = b64decode(operation.findtext("xml", ""), validate=True)
    invoice = _parse(content)
    environment = invoice.findtext("infoTributaria/ambiente", "")
    if environment != TEST_ENVIRONMENT:
        LOGGER.warning("simulator_rejected_fiscal_environment")
    key = AccessKey(invoice.findtext("infoTributaria/claveAcceso", ""))
    if invoice.findtext("infoTributaria/ruc") != key.issuer:
        raise ValueError("Issuer does not match the access key")
    return RECEPTION, key, environment, content


def _envelope() -> tuple[xml.Element, xml.Element]:
    envelope = xml.Element(f"{SOAP}Envelope")
    return envelope, xml.SubElement(envelope, f"{SOAP}Body")


def _fault(reason: str) -> bytes:
    envelope, body = _envelope()
    fault = xml.SubElement(body, f"{SOAP}Fault")
    xml.SubElement(fault, "faultcode").text = "Client"
    xml.SubElement(fault, "faultstring").text = reason
    return xml.tostring(envelope, encoding="unicode").encode()


def _reception(reply: Reply) -> bytes:
    envelope, body = _envelope()
    response = xml.SubElement(body, f"{RECEPTION_NS}{RECEPTION}Response")
    receipt = xml.SubElement(response, "RespuestaRecepcionComprobante")
    xml.SubElement(receipt, "estado").text = reply.status
    if reply.status == "DEVUELTA":
        invoices = xml.SubElement(receipt, "comprobantes")
        invoice = xml.SubElement(invoices, "comprobante")
        messages = xml.SubElement(invoice, "mensajes")
        message = xml.SubElement(messages, "mensaje")
        xml.SubElement(message, "identificador").text = reply.code
        xml.SubElement(message, "tipo").text = "ERROR"
    return xml.tostring(envelope, encoding="unicode").encode()


def _authorization(reply: Reply, access_key: str) -> bytes:
    envelope, body = _envelope()
    response = xml.SubElement(body, f"{AUTHORIZATION_NS}{AUTHORIZATION}Response")
    authorization = xml.SubElement(response, "RespuestaAutorizacionComprobante")
    xml.SubElement(authorization, "claveAccesoConsultada").text = access_key
    found = reply.status == "AUTORIZADO"
    xml.SubElement(authorization, "numeroComprobantes").text = "1" if found else "0"
    matches = xml.SubElement(authorization, "autorizaciones")
    if found and reply.comprobante is not None:
        receipt = xml.SubElement(matches, "autorizacion")
        xml.SubElement(receipt, "estado").text = reply.status
        xml.SubElement(receipt, "numeroAutorizacion").text = access_key
        xml.SubElement(receipt, "ambiente").text = "PRUEBAS"
        xml.SubElement(receipt, "comprobante").text = reply.comprobante.decode("utf-8")
    return xml.tostring(envelope, encoding="unicode").encode().replace(b"\r", b"&#13;")
