import re
from datetime import date
from functools import partial

from invoicing.application.admission.admission_error import (
    REMISSION_FOREIGN_CARRIER_NOT_SUPPORTED,
    REMISSION_MULTIPLE_RECIPIENTS_NOT_SUPPORTED,
    REMISSION_SUPPORT_NOT_SUPPORTED,
    AdmissionError,
)
from invoicing.domain.civil_date import parse_fiscal_date
from invoicing.domain.hashing.canonical_json import JsonValue, PayloadValue
from invoicing.domain.invoice.invoice_payload import QUANTITY_SCALE, decimal_field, payload_entries

CARRIER_TYPES = ("04", "05", "06")
SUPPORT_FIELDS = {"codDocSustento", "numDocSustento", "fechaEmisionDocSustento"}
SUPPORT_NUMBER = re.compile(r"[0-9]{3}-[0-9]{3}-[0-9]{9}")
AUTHORIZATION = re.compile(r"(?:[0-9]{10}|[0-9]{37}|[0-9]{49})")
GOODS_FIELDS = {
    "codigoInterno",
    "codigoAdicional",
    "descripcion",
    "cantidad",
    "detallesAdicionales",
}
MAX_EXTRA_FIELDS = 3


def canonicalize_guide(
    payload: dict[str, PayloadValue], *, defer_policy: bool = False
) -> dict[str, PayloadValue]:
    if not defer_policy:
        _validate_carrier(payload)
    parse = partial(_destination, defer_policy=defer_policy)
    return {**payload, "destinatarios": payload_entries(payload.get("destinatarios"), parse)}


def _validate_carrier(payload: dict[str, PayloadValue]) -> None:
    carrier = payload.get("tipoIdentificacionTransportista")
    if carrier == "08":
        raise AdmissionError(REMISSION_FOREIGN_CARRIER_NOT_SUPPORTED)
    if carrier not in CARRIER_TYPES or "rise" in payload:
        raise ValueError("Invalid carrier")
    destinations = payload.get("destinatarios")
    if isinstance(destinations, list) and len(destinations) > 1:
        raise AdmissionError(REMISSION_MULTIPLE_RECIPIENTS_NOT_SUPPORTED)


def _destination(destination: dict[str, PayloadValue], *, defer_policy: bool) -> PayloadValue:
    if not defer_policy and (SUPPORT_FIELDS | {"numAutDocSustento"}) & destination.keys():
        _validate_support(destination)
    return {**destination, "detalles": payload_entries(destination.get("detalles"), _goods)}


def _validate_support(destination: dict[str, PayloadValue]) -> None:
    kind = destination.get("codDocSustento")
    number = destination.get("numDocSustento")
    if (
        not isinstance(kind, str)
        or not isinstance(number, str)
        or not SUPPORT_NUMBER.fullmatch(number)
    ):
        raise ValueError("Incomplete supporting document")
    parse_fiscal_date(destination.get("fechaEmisionDocSustento"))
    authorization = destination.get("numAutDocSustento")
    if "numAutDocSustento" in destination and (
        not isinstance(authorization, str) or not AUTHORIZATION.fullmatch(authorization)
    ):
        raise ValueError("Invalid supporting authorization")
    if kind not in ("01", "03"):
        raise AdmissionError(REMISSION_SUPPORT_NOT_SUPPORTED)


def _goods(line: dict[str, PayloadValue]) -> PayloadValue:
    if line.keys() - GOODS_FIELDS:
        raise ValueError("Unexpected goods fields")
    extras = line.get("detallesAdicionales", [])
    if not isinstance(extras, list) or len(extras) > MAX_EXTRA_FIELDS:
        raise ValueError("Invalid additional details")
    if any(
        not isinstance(extra, dict)
        or extra.keys() != {"nombre", "valor"}
        or not all(isinstance(value, str) for value in extra.values())
        for extra in extras
    ):
        raise ValueError("Invalid detail attributes")
    return {**line, "cantidad": decimal_field(line.get("cantidad"), QUANTITY_SCALE)}


def validate_transport_dates(payload: dict[str, JsonValue], issue_date: date) -> None:
    start = parse_fiscal_date(payload.get("fechaIniTransporte"))
    end = parse_fiscal_date(payload.get("fechaFinTransporte"))
    if start < issue_date:
        raise ValueError("Transport starts before issue")
    if end < start:
        raise ValueError("Transport ends before departure")
