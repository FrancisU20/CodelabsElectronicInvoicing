from collections.abc import Iterable
from io import BytesIO
from xml.sax.saxutils import escape

from lxml import etree
from reportlab.graphics.barcode.code128 import Code128
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from invoicing.adapters.signing.xml_parser import parse_invoice

BLUE = colors.HexColor("#173851")
LIGHT = colors.HexColor("#E8F0F5")
BODY = getSampleStyleSheet()["Normal"]


class InvoiceRide:
    def render(self, signed_xml: bytes, *, authorization_number: str | None = None) -> bytes:
        root = parse_invoice(signed_xml)
        if root.tag != "factura" or root.get("version") != "2.1.0":
            raise ValueError("RIDE supports factura 2.1.0")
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
            title="RIDE factura electrónica",
            invariant=1,
        )
        barcode = Code128(key, barHeight=28, humanReadable=True)
        document.build(
            [
                _paragraph("<b>FACTURA ELECTRÓNICA</b>"),
                *_identity(root, authorization_number),
                barcode,
                Spacer(1, 10),
                _detail(root),
                *_summary(root),
            ]
        )
        return buffer.getvalue()


def _identity(root: etree._Element, authorization: str | None) -> tuple[Flowable, ...]:
    issuer = root.find("infoTributaria")
    info = root.find("infoFactura")
    if issuer is None or info is None:
        raise ValueError("Incomplete invoice for RIDE")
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
                ("Obligado a llevar contabilidad", "obligadoContabilidad"),
            ),
        ),
        _paragraph(f"<b>Autorización:</b> {escape(authorization or 'Pendiente')}"),
        Spacer(1, 8),
    )


def _detail(root: etree._Element) -> Table:
    lines = tuple(root.findall("detalles/detalle"))
    if not lines:
        raise ValueError("Invoice RIDE requires line items")
    fields = (
        "codigoPrincipal",
        "descripcion",
        "cantidad",
        "precioUnitario",
        "descuento",
        "precioTotalSinImpuesto",
    )
    rows = [["Código", "Descripción", "Cantidad", "P. unitario", "Descuento", "Subtotal"]]
    rows.extend([item.findtext(field, "") for field in fields] for item in lines)
    return _table(rows, [60, 177, 62, 68, 70, 80], header=True)


def _summary(root: etree._Element) -> tuple[Flowable, ...]:
    information = root.findall("infoAdicional/campoAdicional")
    taxes = tuple(
        f"Tributo {tax.findtext('codigo')}/{tax.findtext('codigoPorcentaje')} | "
        f"Base {tax.findtext('baseImponible')} | Valor {tax.findtext('valor')}"
        for tax in root.findall("infoFactura/totalConImpuestos/totalImpuesto")
    )
    payments = tuple(
        f"Forma de pago {item.findtext('formaPago')} | Total {item.findtext('total')}"
        for item in root.findall("infoFactura/pagos/pago")
    )
    return (
        Spacer(1, 10),
        _fields(
            root,
            (
                ("Subtotal", "infoFactura/totalSinImpuestos"),
                ("Descuento", "infoFactura/totalDescuento"),
                ("Total", "infoFactura/importeTotal"),
                ("Moneda", "infoFactura/moneda"),
            ),
        ),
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
