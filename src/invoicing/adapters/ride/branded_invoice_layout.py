from decimal import Decimal
from io import BytesIO
from itertools import zip_longest

from lxml import etree
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Flowable, HRFlowable, Image, Paragraph, Spacer, Table, TableStyle

from invoicing.adapters.ride.ride_fiscal_data import RideFiscalData
from invoicing.adapters.ride.ride_grid import (
    ALTERNATE,
    AMOUNT,
    CELL,
    LABEL,
    RULE,
    SURFACE,
    TOTAL_AMOUNT,
    GridCell,
    field_row,
    field_rows,
    paragraph,
    section_grid,
    side_by_side,
)
from invoicing.adapters.ride.ride_line import RideLine
from invoicing.adapters.ride.ride_payment import RidePayment
from invoicing.adapters.ride.ride_tax import RideTax
from invoicing.application.templates.ride_template import RideTemplate

PAYMENT_LABELS = {
    "01": "Sin utilización del sistema financiero",
    "15": "Compensación de deudas",
    "16": "Tarjeta de débito",
    "17": "Dinero electrónico",
    "18": "Tarjeta prepago",
    "19": "Tarjeta de crédito",
    "20": "Otros con utilización del sistema financiero",
    "21": "Endoso de títulos",
}
VAT_CODE = "2"
TAX_LABELS = {"3": "ICE", "5": "IRBPNR"}

HEADER_COLUMNS = [226, 12, 273]
DETAIL_WIDTHS = [28, 61, 172, 42, 68, 65, 75]
SUMMARY_COLUMNS = [298, 12, 201]
MASTHEAD_COLUMNS = [263, 248]
WORDMARK_BOUNDS = (155, 38)


class BrandedInvoiceLayout:
    def __init__(self, template: RideTemplate, logo: bytes | None) -> None:
        self._template = template
        self._logo = logo
        self._accent = colors.HexColor(template.accent)
        self._heading_style = ParagraphStyle(
            "RideSection",
            parent=LABEL,
            fontSize=9,
            leading=12,
            textColor=self._accent,
        )

    def story(
        self, root: etree._Element, barcode: Flowable, number: str | None, timestamp: str | None
    ) -> list[Flowable]:
        issuer, invoice = root.find("infoTributaria"), root.find("infoFactura")
        if issuer is None or invoice is None:
            raise ValueError("Incomplete invoice for RIDE")
        fiscal = RideFiscalData.read(root, invoice)
        header = side_by_side(
            self._issuer(issuer, invoice),
            self._fiscal(issuer, barcode, number, timestamp),
            HEADER_COLUMNS,
        )
        return [
            self._masthead(issuer),
            Spacer(1, 8),
            HRFlowable(width="100%", thickness=1.2, color=self._accent),
            Spacer(1, 14),
            header,
            Spacer(1, 12),
            self._receiver(invoice),
            Spacer(1, 12),
            self._heading("DETALLE DE LA FACTURA"),
            Spacer(1, 4),
            _detail(fiscal.lines),
            Spacer(1, 12),
            self._summary(root, fiscal),
            Spacer(1, 13),
            HRFlowable(width="100%", thickness=0.45, color=RULE),
            Spacer(1, 5),
            paragraph(self._template.footer, LABEL),
        ]

    def _masthead(self, issuer: etree._Element) -> Table:
        name = issuer.findtext("nombreComercial") or issuer.findtext("razonSocial") or ""
        title = ParagraphStyle(
            "RideMasthead", parent=CELL, fontName="Helvetica-Bold", fontSize=23, leading=28
        )
        invoice_title = ParagraphStyle(
            "RideDocumentTitle", parent=title, alignment=TA_RIGHT, fontSize=18, leading=22
        )
        number = ParagraphStyle("RideDocumentNumber", parent=AMOUNT, textColor=self._accent)
        document: list[Flowable] = [
            paragraph("Factura electrónica", invoice_title),
            paragraph(f"N.º {_serial(issuer)}", number),
        ]
        table = Table([[self._masthead_brand(name, title), document]], colWidths=MASTHEAD_COLUMNS)
        table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        return table

    def _masthead_brand(self, name: str, title: ParagraphStyle) -> Flowable:
        if self._logo is None:
            return paragraph(name, title)
        width, height = WORDMARK_BOUNDS
        return Image(BytesIO(self._logo), width, height, kind="proportional", hAlign="LEFT")

    def _heading(self, text: str) -> Paragraph:
        return paragraph(text, self._heading_style)

    def _issuer(self, issuer: etree._Element, invoice: etree._Element) -> Table:
        fields = field_rows(
            issuer,
            (
                ("Razón social", "razonSocial"),
                ("Dirección matriz", "dirMatriz"),
                ("Agente de retención", "agenteRetencion"),
                ("Régimen RIMPE", "contribuyenteRimpe"),
            ),
        )
        fields.extend(
            field_rows(
                invoice,
                (
                    ("Dir. establecimiento", "dirEstablecimiento"),
                    ("Contribuyente especial", "contribuyenteEspecial"),
                    ("Lleva contabilidad", "obligadoContabilidad"),
                ),
            )
        )
        return section_grid(self._heading("EMISOR"), fields, [81, 145])

    def _receiver(self, invoice: etree._Element) -> Table:
        identity = field_rows(
            invoice,
            (
                ("Razón social / nombres", "razonSocialComprador"),
                ("RUC / cédula", "identificacionComprador"),
                ("Dirección", "direccionComprador"),
            ),
        )
        document = field_rows(
            invoice,
            (
                ("Fecha de emisión", "fechaEmision"),
                ("Guía de remisión", "guiaRemision"),
            ),
        )
        rows: list[list[GridCell]] = [
            [*left, *right] for left, right in zip_longest(identity, document, fillvalue=["", ""])
        ]
        return section_grid(self._heading("RECEPTOR"), rows, [104, 159, 96, 152])

    def _fiscal(
        self, issuer: etree._Element, barcode: Flowable, number: str | None, timestamp: str | None
    ) -> Table:
        environment = (
            "PRUEBAS (CERTIFICACIÓN)" if issuer.findtext("ambiente") == "1" else "PRODUCCIÓN"
        )
        emission_type = issuer.findtext("tipoEmision", "")
        rows: list[list[GridCell]] = [
            field_row("RUC", issuer.findtext("ruc", "")),
            field_row("N.º de factura", _serial(issuer)),
            [[paragraph("N.º de autorización", LABEL), paragraph(number or "Pendiente")], ""],
            *([field_row("Fecha y hora de autorización", timestamp)] if timestamp else []),
            field_row("Ambiente", environment),
            field_row("Emisión", "NORMAL" if emission_type == "1" else emission_type),
            [[paragraph("Clave de acceso", LABEL), barcode, Spacer(1, 6)], ""],
        ]
        return section_grid(
            self._heading("AUTORIZACIÓN Y CONTROL FISCAL"),
            rows,
            [91, 182],
            wide_rows=(3, len(rows)),
        )

    def _summary(self, root: etree._Element, fiscal: RideFiscalData) -> Table:
        extras = [
            field_row(field.get("nombre", ""), field.text or "")
            for field in root.findall("infoAdicional/campoAdicional")
        ]
        payments = self._payments(fiscal.payments)
        totals = _totals(fiscal)
        summary = [
            *(
                [
                    section_grid(self._heading("INFORMACIÓN ADICIONAL"), extras, [105, 193]),
                    Spacer(1, 8),
                ]
                if extras
                else []
            ),
            *payments,
        ]
        table = _totals_grid(self._heading("TOTALES"), totals, self._accent)
        return side_by_side(summary, table, SUMMARY_COLUMNS)

    def _payments(self, payments: tuple[RidePayment, ...]) -> list[Flowable]:
        if not payments:
            return []
        rows: list[list[GridCell]] = [
            [paragraph(heading, LABEL) for heading in ("Cód.", "Forma de pago", "Valor", "Plazo")],
            *(_payment(payment) for payment in payments),
        ]
        return [section_grid(self._heading("FORMA DE PAGO"), rows, [33, 157, 52, 56])]


def _serial(issuer: etree._Element) -> str:
    return "-".join(issuer.findtext(field, "") for field in ("estab", "ptoEmi", "secuencial"))


def _payment(payment: RidePayment) -> list[GridCell]:
    code = payment.code or ""
    return [
        paragraph(code),
        paragraph(PAYMENT_LABELS.get(code, "Código de pago")),
        paragraph(payment.amount or "", AMOUNT),
        paragraph(f"{payment.term} {payment.unit or ''}".strip() if payment.term else ""),
    ]


def _totals(fiscal: RideFiscalData) -> list[tuple[str, str]]:
    return [
        *(
            (f"Subtotal {_tax_label(tax, fiscal.line_taxes)}", tax.base or "")
            for tax in fiscal.taxes
            if tax.code == VAT_CODE
        ),
        ("Subtotal sin impuestos", fiscal.subtotal),
        ("Total descuento", fiscal.discount),
        *((_tax_label(tax, fiscal.line_taxes), tax.amount or "") for tax in fiscal.taxes),
        ("Propina", fiscal.tip),
        ("Moneda", fiscal.currency),
        ("Valor total", fiscal.total),
    ]


def _totals_grid(heading: Paragraph, totals: list[tuple[str, str]], accent: colors.Color) -> Table:
    rows: list[list[GridCell]] = [
        [paragraph(label, LABEL), paragraph(value, AMOUNT)] for label, value in totals[:-1] if value
    ]
    label, value = totals[-1]
    final_label = ParagraphStyle("RideTotalLabel", parent=LABEL, fontSize=8.5, textColor=accent)
    final_amount = ParagraphStyle(
        "RideTotalAmount", parent=TOTAL_AMOUNT, fontSize=13, leading=16, textColor=accent
    )
    rows.append([paragraph(label, final_label), paragraph(value, final_amount)])
    table = section_grid(heading, rows, [135, 66])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, -1), (-1, -1), SURFACE),
                ("LINEABOVE", (0, -1), (-1, -1), 0.8, accent),
                ("TOPPADDING", (0, -1), (-1, -1), 6),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 6),
            ]
        )
    )
    return table


def _tax_label(tax: RideTax, lines: tuple[RideTax, ...]) -> str:
    code = tax.code or ""
    category = tax.category or ""
    if code != VAT_CODE:
        return TAX_LABELS.get(code, f"Impuesto {code}")
    labels = {"6": "no objeto de IVA", "7": "exento de IVA"}
    if category in labels:
        return labels[category]
    rates = {
        Decimal(line.rate)
        for line in lines
        if line.code == code and line.category == category and line.rate
    }
    if len(rates) == 1:
        return f"IVA {next(iter(rates)).normalize():f}%"
    return f"IVA cód. {category}"


def _detail(lines: tuple[RideLine, ...]) -> Table:
    headings = ("N.º", "Código", "Descripción", "Cant.", "P. unitario", "Descuento", "Subtotal")
    rows = [
        [paragraph(heading, LABEL) for heading in headings],
        *(_detail_row(index, line) for index, line in enumerate(lines, start=1)),
    ]
    table = Table(rows, colWidths=DETAIL_WIDTHS, repeatRows=1, hAlign="LEFT", splitInRow=1)
    table.setStyle(
        TableStyle(
            [
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ALTERNATE]),
                ("BACKGROUND", (0, 0), (-1, 0), SURFACE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("GRID", (0, 0), (-1, -1), 0.45, RULE),
            ]
        )
    )
    return table


def _detail_row(index: int, line: RideLine) -> list[Paragraph]:
    return [
        paragraph(str(index), CELL),
        paragraph(line.code),
        paragraph(line.description),
        *(paragraph(value, AMOUNT) for value in line.amounts),
    ]
