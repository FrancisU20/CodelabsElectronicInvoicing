from collections.abc import Callable
from itertools import zip_longest

from lxml import etree
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Flowable, Paragraph, Spacer, Table

from invoicing.adapters.ride.ride_grid import (
    AMOUNT,
    CELL,
    LABEL,
    GridCell,
    detail_grid,
    field_row,
    field_rows,
    paragraph,
    section_grid,
)
from invoicing.adapters.ride.ride_rows import SUPPORT_NAMES, goods_rows, reason_rows, retention_row
from invoicing.adapters.signing.document_xml_profile import DocumentXmlProfile
from invoicing.domain.document_family import DocumentFamily

NUMERIC_LABEL = ParagraphStyle("RideNumericLabel", parent=LABEL, alignment=AMOUNT.alignment)

type Heading = Callable[[str], Paragraph]
type Sections = tuple[list[Flowable], list[tuple[str, str]]]


def _paired(title: Paragraph, left: list[list[GridCell]], right: list[list[GridCell]]) -> Table:
    rows: list[list[GridCell]] = [
        [*first, *second] for first, second in zip_longest(left, right, fillvalue=["", ""])
    ]
    return section_grid(title, rows, [104, 159, 96, 152])


def recipient_grid(root: etree._Element, info: etree._Element, heading: Heading) -> Table:
    profile = DocumentXmlProfile.identify(root)
    family = DocumentFamily(root.findtext("infoTributaria/codDoc", ""))
    if family == DocumentFamily.REMISSION_GUIDE:
        return _carrier(info, profile.issue_date(root), heading)
    title, party = {
        DocumentFamily.PURCHASE_SETTLEMENT: ("PROVEEDOR", "Proveedor"),
        DocumentFamily.WITHHOLDING: ("SUJETO RETENIDO", "SujetoRetenido"),
    }.get(family, ("RECEPTOR", "Comprador"))
    label = "RUC / cédula" if family == DocumentFamily.INVOICE else "Identificación"
    identity = field_rows(
        info,
        (
            ("Razón social / nombres", profile.recipient_name),
            (label, f"identificacion{party}"),
            ("Dirección", f"direccion{party}"),
        ),
    )
    reference = field_rows(
        info,
        (
            ("Fecha de emisión", "fechaEmision"),
            ("Guía de remisión", "guiaRemision"),
            ("Factura modificada", "numDocModificado"),
            ("Fecha de factura", "fechaEmisionDocSustento"),
            ("Período fiscal", "periodoFiscal"),
            ("Parte relacionada", "parteRel"),
        ),
    )
    return _paired(heading(title), identity, reference)


def _carrier(info: etree._Element, issued: str, heading: Heading) -> Table:
    kind = info.findtext("tipoIdentificacionTransportista", "")
    label = {"04": "RUC", "05": "Cédula", "06": "Pasaporte"}.get(kind, kind)
    carrier = field_rows(
        info,
        (
            ("Transportista", "razonSocialTransportista"),
            (label, "rucTransportista"),
            ("Placa", "placa"),
            ("Punto de partida", "dirPartida"),
        ),
    )
    dates = field_rows(
        info,
        (("Inicio del traslado", "fechaIniTransporte"), ("Fin del traslado", "fechaFinTransporte")),
    )
    return _paired(heading("TRANSPORTE"), carrier, [field_row("Fecha de emisión", issued), *dates])


def _details(
    headers: tuple[str, ...], values: list[list[str]], widths: list[int], numeric: int
) -> Table:
    return detail_grid(_detail_rows(headers, values, numeric), widths)


def _detail_rows(
    headers: tuple[str, ...], values: list[list[str]], numeric: int
) -> list[list[Paragraph]]:
    return [
        [
            paragraph(title, NUMERIC_LABEL if index >= numeric else LABEL)
            for index, title in enumerate(headers)
        ],
        *(
            [
                paragraph(value, AMOUNT if index >= numeric else CELL)
                for index, value in enumerate(row)
            ]
            for row in values
        ),
    ]


def family_sections(root: etree._Element, info: etree._Element, heading: Heading) -> Sections:
    family = DocumentFamily(root.findtext("infoTributaria/codDoc", ""))
    if family == DocumentFamily.WITHHOLDING:
        profile = DocumentXmlProfile.identify(root)
        sections = [
            element
            for support in root.findall("docsSustento/docSustento")
            for element in _support(support, heading)
        ]
        return sections, [(profile.total_label, profile.total_text(root))]
    if family == DocumentFamily.REMISSION_GUIDE:
        return [
            element
            for destination in root.findall("destinatarios/destinatario")
            for element in _destination(destination, heading)
        ], []
    return _debit(root, info, heading)


def _debit(root: etree._Element, info: etree._Element, heading: Heading) -> Sections:
    reasons = _details(("Motivo", "Valor"), reason_rows(root), [405, 106], 1)
    taxes = info.findall("impuestos/impuesto")
    totals = [
        ("Subtotal sin impuestos", info.findtext("totalSinImpuestos", "")),
        *((f"IVA {tax.findtext('tarifa')}%", tax.findtext("valor", "")) for tax in taxes),
        ("Valor total", info.findtext("valorTotal", "")),
    ]
    bases = _details(
        ("Base imponible", "Tarifa IVA (%)", "IVA"),
        [
            [tax.findtext(field, "") for field in ("baseImponible", "tarifa", "valor")]
            for tax in taxes
        ],
        [191, 160, 160],
        0,
    )
    return [
        heading("MOTIVOS DEL DÉBITO"),
        Spacer(1, 4),
        reasons,
        Spacer(1, 12),
        heading("IMPUESTOS"),
        Spacer(1, 4),
        bases,
    ], totals


def _support(support: etree._Element, heading: Heading) -> list[Flowable]:
    fields = _reference(support, heading)
    rows = _detail_rows(
        ("Impuesto", "Código", "Base imponible", "Porcentaje (%)", "Valor retenido"),
        list(map(retention_row, support.findall("retenciones/retencion"))),
        2,
    )
    taxes = detail_grid(rows, [81, 72, 121, 116, 121], reference=fields)
    return [taxes, Spacer(1, 8)]


def _reference(source: etree._Element, heading: Heading) -> list[Flowable]:
    code = source.findtext("codDocSustento")
    if not code:
        return []
    rows = field_rows(
        source,
        (
            (SUPPORT_NAMES.get(code, code), "numDocSustento"),
            ("Fecha de emisión", "fechaEmisionDocSustento"),
            ("N.º de autorización", "numAutDocSustento"),
        ),
    )
    return [section_grid(heading("DOCUMENTO DE SUSTENTO"), rows, [130, 381]), Spacer(1, 8)]


def _destination(destination: etree._Element, heading: Heading) -> list[Flowable]:
    identity = field_rows(
        destination,
        (
            ("Razón social / nombres", "razonSocialDestinatario"),
            ("Identificación", "identificacionDestinatario"),
            ("Dirección", "dirDestinatario"),
        ),
    )
    route = field_rows(
        destination,
        (
            ("Motivo del traslado", "motivoTraslado"),
            ("Ruta", "ruta"),
            ("Establecimiento", "codEstabDestino"),
            ("Doc. aduanero", "docAduaneroUnico"),
        ),
    )
    goods = _details(
        ("Código", "Descripción", "Cantidad"), goods_rows(destination), [100, 313, 98], 2
    )
    return [
        _paired(heading("DESTINATARIO"), identity, route),
        Spacer(1, 10),
        *_reference(destination, heading),
        heading("BIENES TRANSPORTADOS"),
        Spacer(1, 4),
        goods,
        Spacer(1, 6),
    ]
