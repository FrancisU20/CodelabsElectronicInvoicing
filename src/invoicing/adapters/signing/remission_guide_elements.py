from lxml import etree
from lxml.builder import E

from invoicing.adapters.signing.xml_fields import xml_fields, xml_text
from invoicing.domain.access_key import AccessKey
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.payload_rows import rows
from invoicing.ports.services.invoice_issuer import InvoiceIssuer

CARRIER_FIELDS = (
    "dirEstablecimiento",
    "dirPartida",
    "razonSocialTransportista",
    "tipoIdentificacionTransportista",
    "rucTransportista",
)
TRANSPORT_FIELDS = ("fechaIniTransporte", "fechaFinTransporte", "placa")
DESTINATION_FIELDS = (
    "identificacionDestinatario",
    "razonSocialDestinatario",
    "dirDestinatario",
    "motivoTraslado",
    "docAduaneroUnico",
    "codEstabDestino",
    "ruta",
    "codDocSustento",
    "numDocSustento",
    "numAutDocSustento",
    "fechaEmisionDocSustento",
)
GOODS_FIELDS = ("codigoInterno", "codigoAdicional", "descripcion", "cantidad")


def remission_guide_elements(
    issuer: InvoiceIssuer, _key: AccessKey, payload: dict[str, JsonValue]
) -> tuple[etree._Element, ...]:
    return (
        E.infoGuiaRemision(
            *xml_fields(payload, CARRIER_FIELDS),
            E.obligadoContabilidad("SI" if issuer.accounting_required else "NO"),
            *xml_fields(payload, TRANSPORT_FIELDS),
        ),
        E.destinatarios(*map(_destination, rows(payload.get("destinatarios")))),
    )


def _destination(destination: dict[str, JsonValue]) -> etree._Element:
    if destination.keys() - set(DESTINATION_FIELDS) - {"detalles"}:
        raise ValueError("Unexpected recipient field")
    return E.destinatario(
        *xml_fields(destination, DESTINATION_FIELDS),
        E.detalles(*map(_goods, rows(destination.get("detalles")))),
    )


def _goods(line: dict[str, JsonValue]) -> etree._Element:
    detail = E.detalle(*xml_fields(line, GOODS_FIELDS))
    extras = line.get("detallesAdicionales")
    if extras:
        detail.append(
            E.detallesAdicionales(
                *(
                    E.detAdicional(
                        nombre=xml_text(extra.get("nombre")), valor=xml_text(extra.get("valor"))
                    )
                    for extra in rows(extras)
                )
            )
        )
    return detail
