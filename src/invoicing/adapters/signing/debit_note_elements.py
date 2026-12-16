from lxml import etree
from lxml.builder import E

from invoicing.adapters.signing.xml_fields import xml_fields
from invoicing.domain.access_key import AccessKey
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.payload_rows import rows
from invoicing.ports.services.invoice_issuer import InvoiceIssuer


def debit_note_elements(
    issuer: InvoiceIssuer, key: AccessKey, payload: dict[str, JsonValue]
) -> tuple[etree._Element, ...]:
    return E.infoNotaDebito(
        E.fechaEmision(key.issue_date.strftime("%d/%m/%Y")),
        *xml_fields(
            payload,
            ("tipoIdentificacionComprador", "razonSocialComprador", "identificacionComprador"),
        ),
        E.obligadoContabilidad("SI" if issuer.accounting_required else "NO"),
        E.codDocModificado(DocumentFamily.INVOICE),
        *xml_fields(payload, ("numDocModificado", "fechaEmisionDocSustento", "totalSinImpuestos")),
        _group(
            payload, "impuesto", ("codigo", "codigoPorcentaje", "tarifa", "baseImponible", "valor")
        ),
        *xml_fields(payload, ("valorTotal",)),
        _group(payload, "pago", ("formaPago", "total", "plazo", "unidadTiempo")),
    ), _group(payload, "motivo", ("razon", "valor"))


def _group(payload: dict[str, JsonValue], name: str, fields: tuple[str, ...]) -> etree._Element:
    group = f"{name}s"
    return E(group, *(E(name, *xml_fields(entry, fields)) for entry in rows(payload[group])))
