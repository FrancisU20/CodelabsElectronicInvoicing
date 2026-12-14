from lxml import etree
from lxml.builder import E

from invoicing.domain.access_key import AccessKey
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.withholding.withholding_payload import rows
from invoicing.ports.services.invoice_issuer import InvoiceIssuer

SUBJECT_FIELDS = (
    "tipoIdentificacionSujetoRetenido",
    "tipoSujetoRetenido",
    "parteRel",
    "razonSocialSujetoRetenido",
    "identificacionSujetoRetenido",
    "periodoFiscal",
)
SUPPORT_FIELDS = (
    "codSustento",
    "codDocSustento",
    "numDocSustento",
    "fechaEmisionDocSustento",
    "fechaRegistroContable",
    "numAutDocSustento",
    "pagoLocExt",
    "totalSinImpuestos",
    "importeTotal",
)
TAX_FIELDS = (
    "codImpuestoDocSustento",
    "codigoPorcentaje",
    "baseImponible",
    "tarifa",
    "valorImpuesto",
)
RETENTION_FIELDS = (
    "codigo",
    "codigoRetencion",
    "baseImponible",
    "porcentajeRetener",
    "valorRetenido",
)
PAYMENT_FIELDS = ("formaPago", "total")
SUPPORT_GROUPS = frozenset({"impuestosDocSustento", "retenciones", "pagos"})


def withholding_elements(
    issuer: InvoiceIssuer, key: AccessKey, payload: dict[str, JsonValue]
) -> tuple[etree._Element, ...]:
    return (
        E.infoCompRetencion(
            E.fechaEmision(key.issue_date.strftime("%d/%m/%Y")),
            E.obligadoContabilidad("SI" if issuer.accounting_required else "NO"),
            *_fields(payload, SUBJECT_FIELDS),
        ),
        E.docsSustento(*map(_support, rows(payload.get("docsSustento")))),
    )


def _support(support: dict[str, JsonValue]) -> etree._Element:
    if support.keys() - SUPPORT_GROUPS - set(SUPPORT_FIELDS):
        raise ValueError("Unexpected withholding support fields")
    return E.docSustento(
        *_fields(support, SUPPORT_FIELDS),
        _group(
            support.get("impuestosDocSustento"),
            "impuestosDocSustento",
            "impuestoDocSustento",
            TAX_FIELDS,
        ),
        _group(support.get("retenciones"), "retenciones", "retencion", RETENTION_FIELDS),
        _group(support.get("pagos"), "pagos", "pago", PAYMENT_FIELDS),
    )


def _group(value: JsonValue, container: str, entry: str, fields: tuple[str, ...]) -> etree._Element:
    records = rows(value)
    if any(record.keys() - set(fields) for record in records):
        raise ValueError("Unexpected withholding row fields")
    return E(container, *(E(entry, *_fields(record, fields)) for record in records))


def _fields(record: dict[str, JsonValue], fields: tuple[str, ...]) -> tuple[etree._Element, ...]:
    return tuple(E(field, _text(record[field])) for field in fields if field in record)


def _text(value: JsonValue) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected a withholding XML string")
    return value
