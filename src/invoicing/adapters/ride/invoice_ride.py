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

BLUE = colors.HexColor("#173851")
LIGHT = colors.HexColor("#E8F0F5")
BODY = getSampleStyleSheet()["Normal"]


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
    fiscal = RideFiscalData.read(root, invoice)
    return [
        _paragraph(f"<b>{profile.title.upper()}</b>"),
        *_identity(issuer, invoice, authorization),
        barcode,
        Spacer(1, 10),
        _detail(fiscal.lines),
        *_summary(root, fiscal),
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
                ("Emisor", "razonSocial"),
                ("RUC", "ruc"),
                ("Dirección matriz", "dirMatriz"),
                ("Nombre comercial", "nombreComercial"),
            ),
        ),
        _fields(
            info,
            (
                ("Receptor", "razonSocialComprador"),
                ("Identificación", "identificacionComprador"),
                ("Fecha de emisión", "fechaEmision"),
                ("Documento modificado", "numDocModificado"),
                ("Emisión del documento modificado", "fechaEmisionDocSustento"),
                ("Motivo", "motivo"),
                ("Obligado a llevar contabilidad", "obligadoContabilidad"),
            ),
        ),
        _paragraph(f"<b>Autorización:</b> {escape(authorization or 'Pendiente')}"),
        Spacer(1, 8),
    )


def _detail(lines: tuple[RideLine, ...]) -> Table:
    rows = [
        ["Código", "Descripción", "Cantidad", "P. unitario", "Descuento", "Subtotal"],
        *([line.code, line.description, *line.amounts] for line in lines),
    ]
    return _table(rows, [60, 177, 62, 68, 70, 80], header=True)


def _summary(root: etree._Element, fiscal: RideFiscalData) -> tuple[Flowable, ...]:
    information = root.findall("infoAdicional/campoAdicional")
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
        *(
            _paragraph(f"<b>{escape(field.get('nombre', ''))}</b> {escape(field.text or '')}")
            for field in information
        ),
    )


def _fields(root: etree._Element, fields: Iterable[tuple[str, str]]) -> Table:
    rows = [[label, value] for label, field in fields if (value := root.findtext(field))]
    return _table(rows, [150, 367])


def _paragraph(text: str) -> Paragraph:
    return Paragraph(text, BODY)


def _table(rows: list[list[str]], widths: list[int], *, header: bool = False) -> Table:
    table = Table(
        [[_paragraph(escape(value)) for value in row] for row in rows],
        colWidths=widths,
        repeatRows=int(header),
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
