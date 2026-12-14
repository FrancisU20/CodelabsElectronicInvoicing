from collections.abc import Iterable
from io import BytesIO
from xml.sax.saxutils import escape

from lxml import etree
from reportlab.graphics.barcode.code128 import Code128
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from invoicing.adapters.ride.branded_invoice_layout import BrandedInvoiceLayout
from invoicing.adapters.ride.ride_fiscal_data import RideFiscalData
from invoicing.adapters.ride.ride_line import RideLine
from invoicing.adapters.signing.document_xml_profile import DocumentXmlProfile
from invoicing.adapters.signing.xml_parser import parse_invoice
from invoicing.domain.document_family import DocumentFamily

BLUE = colors.HexColor("#173851")
LIGHT = colors.HexColor("#E8F0F5")
BODY = getSampleStyleSheet()["Normal"]
SUPPORT_NAMES = {"01": "Factura", "03": "Liquidación de compra"}
TAX_NAMES = {"1": "Renta", "2": "IVA", "6": "ISD"}


class InvoiceRide:
    def __init__(self, layout: BrandedInvoiceLayout | None = None) -> None:
        self._layout = layout

    def render(
        self,
        signed_xml: bytes,
        *,
        authorization_number: str | None = None,
        authorization_timestamp: str | None = None,
    ) -> bytes:
        root = parse_invoice(signed_xml)
        profile = DocumentXmlProfile.identify(root)
        key = root.findtext("infoTributaria/claveAcceso")
        if key is None or len(key) != 49 or not key.isascii() or not key.isdecimal():
            raise ValueError("Missing fiscal access key")
        buffer = BytesIO()
        document = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            rightMargin=36,
            leftMargin=36,
            topMargin=36,
            bottomMargin=36,
            title=f"RIDE {profile.title.lower()}",
            invariant=1,
        )
        barcode = Code128(key, barHeight=28, humanReadable=True)
        if self._layout is not None and profile.root == "factura":
            document.build(
                self._layout.story(root, barcode, authorization_number, authorization_timestamp)
            )
            return buffer.getvalue()
        document.build(_generic_story(root, barcode, authorization_number, profile))
        return buffer.getvalue()


def _generic_story(
    root: etree._Element, barcode: Flowable, authorization: str | None, profile: DocumentXmlProfile
) -> list[Flowable]:
    issuer, invoice = root.find("infoTributaria"), root.find(profile.information)
    if issuer is None or invoice is None:
        raise ValueError("Incomplete invoice for RIDE")
    return [
        _paragraph(f"<b>{profile.title.upper()}</b>"),
        *_identity(issuer, invoice, authorization),
        barcode,
        Spacer(1, 10),
        *_fiscal_sections(root, invoice, profile),
        *(
            _paragraph(f"<b>{escape(field.get('nombre', ''))}</b> {escape(field.text or '')}")
            for field in root.findall("infoAdicional/campoAdicional")
        ),
    ]


def _fiscal_sections(
    root: etree._Element, information: etree._Element, profile: DocumentXmlProfile
) -> tuple[Flowable, ...]:
    family = root.findtext("infoTributaria/codDoc")
    if family == DocumentFamily.DEBIT_NOTE:
        return _debit_sections(root, information)
    if family == DocumentFamily.REMISSION_GUIDE:
        return _transport(root, information, profile)
    if family == DocumentFamily.WITHHOLDING:
        return (
            *(_support_table(support) for support in root.findall("docsSustento/docSustento")),
            Spacer(1, 10),
            _table([[profile.total_label, profile.total_text(root)]], [407, 110]),
        )
    fiscal = RideFiscalData.read(root, information)
    return (_detail(fiscal.lines), *_summary(fiscal))


def _transport(
    root: etree._Element, info: etree._Element, profile: DocumentXmlProfile
) -> tuple[Flowable, ...]:
    destination = root.find("destinatarios/destinatario")
    if destination is None:
        raise ValueError("Missing guide recipient")
    carrier = info.findtext("tipoIdentificacionTransportista", "")
    identities = {"04": "RUC", "05": "Cédula", "06": "Pasaporte"}
    return (
        _table([["Fecha de emisión", profile.issue_date(root)]], [150, 367]),
        _fields(
            info,
            (
                ("Transportista", "razonSocialTransportista"),
                (identities.get(carrier, carrier), "rucTransportista"),
                ("Placa", "placa"),
                ("Partida", "dirPartida"),
                ("Inicio del traslado", "fechaIniTransporte"),
                ("Fin del traslado", "fechaFinTransporte"),
            ),
        ),
        _destination_fields(destination),
        *_guide_support(destination),
        Spacer(1, 10),
        _goods_table(destination),
    )


def _destination_fields(destination: etree._Element) -> Table:
    return _fields(
        destination,
        (
            ("Destinatario", "razonSocialDestinatario"),
            ("Identificación", "identificacionDestinatario"),
            ("Dirección", "dirDestinatario"),
            ("Motivo", "motivoTraslado"),
            ("Ruta", "ruta"),
            ("Establecimiento", "codEstabDestino"),
            ("Documento aduanero", "docAduaneroUnico"),
        ),
    )


def _guide_support(destination: etree._Element) -> tuple[Flowable, ...]:
    kind = destination.findtext("codDocSustento")
    if not kind:
        return ()
    return (
        _fields(
            destination,
            (
                (SUPPORT_NAMES.get(kind, kind), "numDocSustento"),
                ("Emisión del sustento", "fechaEmisionDocSustento"),
                ("Autorización del sustento", "numAutDocSustento"),
            ),
        ),
    )


def _goods_table(destination: etree._Element) -> Table:
    rows = [
        ["Código", "Descripción", "Cantidad"],
        *(
            [
                line.findtext("codigoInterno") or line.findtext("codigoAdicional") or "",
                line.findtext("descripcion", ""),
                line.findtext("cantidad", ""),
            ]
            for line in destination.findall("detalles/detalle")
        ),
    ]
    return _table(rows, [110, 290, 117], header_rows=1)


def _support_table(support: etree._Element) -> Table:
    number = support.findtext("numDocSustento", "")
    kind = support.findtext("codDocSustento", "")
    name = SUPPORT_NAMES.get(kind, kind)
    issued = support.findtext("fechaEmisionDocSustento", "")
    rows = [
        [f"Sustento {name}   |   N.º {number}   |   Fecha de emisión {issued}", "", "", "", ""],
        ["Impuesto", "Código", "Base imponible", "Porcentaje (%)", "Valor retenido"],
        *map(_retention_row, support.findall("retenciones/retencion")),
    ]
    table = _table(rows, [78, 80, 130, 110, 119], header_rows=2)
    table.setStyle(TableStyle([("SPAN", (0, 0), (-1, 0))]))
    table.spaceBefore = 8
    return table


def _retention_row(entry: etree._Element) -> list[str]:
    tax = entry.findtext("codigo", "")
    return [
        TAX_NAMES.get(tax, tax),
        entry.findtext("codigoRetencion", ""),
        entry.findtext("baseImponible", ""),
        entry.findtext("porcentajeRetener", ""),
        entry.findtext("valorRetenido", ""),
    ]


def _identity(
    issuer: etree._Element, info: etree._Element, authorization: str | None
) -> tuple[Flowable, ...]:
    serial = "-".join(issuer.findtext(field, "") for field in ("estab", "ptoEmi", "secuencial"))
    environment = "CERTIFICACIÓN" if issuer.findtext("ambiente") == "1" else "PRODUCCIÓN"
    return (
        _paragraph(f"<b>No. {escape(serial)}</b> | {environment}"),
        _fields(
            issuer,
            (
                (
                    "Agente de retención"
                    if issuer.findtext("codDoc") == DocumentFamily.WITHHOLDING
                    else "Emisor",
                    "razonSocial",
                ),
                ("RUC", "ruc"),
                ("Dirección matriz", "dirMatriz"),
                ("Nombre comercial", "nombreComercial"),
            ),
        ),
        _recipient(info),
        _paragraph(f"<b>Autorización:</b> {escape(authorization or 'Pendiente')}"),
        Spacer(1, 8),
    )


def _recipient(info: etree._Element) -> Table:
    return _fields(
        info,
        (
            ("Vendedor", "razonSocialProveedor"),
            ("Identificación", "identificacionProveedor"),
            ("Dirección", "direccionProveedor"),
            ("Receptor", "razonSocialComprador"),
            ("Identificación", "identificacionComprador"),
            ("Sujeto retenido", "razonSocialSujetoRetenido"),
            ("Identificación", "identificacionSujetoRetenido"),
            ("Parte relacionada", "parteRel"),
            ("Período fiscal", "periodoFiscal"),
            ("Fecha de emisión", "fechaEmision"),
            ("Documento modificado", "numDocModificado"),
            ("Emisión del documento modificado", "fechaEmisionDocSustento"),
            ("Motivo", "motivo"),
            ("Obligado a llevar contabilidad", "obligadoContabilidad"),
        ),
    )


def _detail(lines: tuple[RideLine, ...]) -> Table:
    rows = [
        ["Código", "Descripción", "Cantidad", "P. unitario", "Descuento", "Subtotal"],
        *([line.code, line.description, *line.amounts] for line in lines),
    ]
    return _table(rows, [60, 177, 62, 68, 70, 80], header_rows=1)


def _summary(fiscal: RideFiscalData) -> tuple[Flowable, ...]:
    taxes = tuple(
        f"Tributo {tax.code}/{tax.category} | Base {tax.base} | Valor {tax.amount}"
        for tax in fiscal.taxes
    )
    payments = tuple(
        f"Forma de pago {payment.code} | Total {payment.amount}" for payment in fiscal.payments
    )
    amounts = (
        ("Subtotal", fiscal.subtotal),
        ("Descuento", fiscal.discount),
        ("Total", fiscal.total),
        ("Moneda", fiscal.currency),
    )
    return (
        Spacer(1, 10),
        _table([[label, value] for label, value in amounts if value], [150, 367]),
        *(_paragraph(escape(line)) for line in (*taxes, *payments)),
    )


def _fields(root: etree._Element, fields: Iterable[tuple[str, str]]) -> Table:
    rows = [[label, value] for label, field in fields if (value := root.findtext(field))]
    return _table(rows, [150, 367])


def _paragraph(text: str) -> Paragraph:
    return Paragraph(text, BODY)


def _table(rows: list[list[str]], widths: list[int], *, header_rows: int = 0) -> Table:
    table = Table(
        [[_paragraph(escape(value)) for value in row] for row in rows],
        colWidths=widths,
        repeatRows=header_rows,
    )
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -1), 0.35, LIGHT),
                ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
                ("TEXTCOLOR", (0, 0), (-1, -1), BLUE),
            ]
        )
    )
    return table


def _debit_sections(root: etree._Element, info: etree._Element) -> tuple[Flowable, ...]:
    return (
        _table(
            [
                ["Motivo", "Valor"],
                *[
                    [reason.findtext("razon", ""), reason.findtext("valor", "")]
                    for reason in root.findall("motivos/motivo")
                ],
            ],
            [407, 110],
            header_rows=1,
        ),
        _fields(info, (("Subtotal", "totalSinImpuestos"),)),
        *(
            _fields(
                tax,
                (
                    ("Base imponible", "baseImponible"),
                    ("Tarifa IVA (%)", "tarifa"),
                    ("IVA", "valor"),
                ),
            )
            for tax in info.findall("impuestos/impuesto")
        ),
        _fields(info, (("Total", "valorTotal"),)),
        *(
            _fields(
                payment,
                (
                    ("Forma de pago", "formaPago"),
                    ("Importe", "total"),
                    ("Plazo", "plazo"),
                    ("Unidad", "unidadTiempo"),
                ),
            )
            for payment in info.findall("pagos/pago")
        ),
    )
