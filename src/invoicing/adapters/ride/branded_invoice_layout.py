from decimal import Decimal
from io import BytesIO

from lxml import etree
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable, HRFlowable, Image, Paragraph, Spacer, Table, TableStyle

from invoicing.adapters.ride.family_sections import family_sections, recipient_grid
from invoicing.adapters.ride.ride_fiscal_data import RideFiscalData
from invoicing.adapters.ride.ride_grid import (
    AMOUNT,
    CELL,
    LABEL,
    RULE,
    GridCell,
    detail_grid,
    field_row,
    field_rows,
    paragraph,
    section_grid,
    side_by_side,
    totals_grid,
)
from invoicing.adapters.ride.ride_line import RideLine
from invoicing.adapters.ride.ride_payment import RidePayment
from invoicing.adapters.ride.ride_tax import RideTax
from invoicing.adapters.signing.document_xml_profile import DocumentXmlProfile
from invoicing.application.templates.ride_template import RideTemplate
from invoicing.domain.document_family import DocumentFamily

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
DETAIL_WIDTHS = [28, 61, 152, 62, 68, 65, 75]
SUMMARY_COLUMNS = [298, 12, 201]
MASTHEAD_COLUMNS = [263, 248]
LONG_TITLE_COLUMNS = [193, 318]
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
        profile = DocumentXmlProfile.identify(root)
        issuer, invoice = root.find("infoTributaria"), root.find(profile.information)
        if issuer is None or invoice is None:
            raise ValueError("Incomplete invoice for RIDE")
        family = DocumentFamily(issuer.findtext("codDoc", ""))
        header = side_by_side(
            self._issuer(issuer, invoice),
            self._fiscal(issuer, barcode, number, timestamp),
            HEADER_COLUMNS,
        )
        return [
            self._masthead(issuer, profile.title),
            Spacer(1, 8),
            HRFlowable(width="100%", thickness=1.2, color=self._accent),
            Spacer(1, 14),
            header,
            Spacer(1, 12),
            *self._body(root, invoice, family),
            Spacer(1, 13),
            HRFlowable(width="100%", thickness=0.45, color=RULE),
            Spacer(1, 5),
            paragraph(self._template.footer, LABEL),
        ]

    def _body(
        self, root: etree._Element, info: etree._Element, family: DocumentFamily
    ) -> list[Flowable]:
        receiver = recipient_grid(root, info, self._heading)
        if family in (
            DocumentFamily.REMISSION_GUIDE,
            DocumentFamily.WITHHOLDING,
            DocumentFamily.DEBIT_NOTE,
        ):
            sections, totals = family_sections(root, info, self._heading)
            payments = tuple(map(RidePayment.read, info.findall("pagos/pago")))
            return [
                receiver,
                Spacer(1, 12),
                *sections,
                Spacer(1, 12),
                self._summary(root, payments, totals),
            ]
        fiscal = RideFiscalData.read(root, info)
        title = {
            DocumentFamily.INVOICE: "DETALLE DE LA FACTURA",
            DocumentFamily.CREDIT_NOTE: "DETALLE DE LA NOTA DE CRÉDITO",
            DocumentFamily.PURCHASE_SETTLEMENT: "DETALLE DE LA COMPRA",
        }[family]
        return [
            receiver,
            Spacer(1, 12),
            self._heading(title),
            Spacer(1, 4),
            _detail(fiscal.lines),
            Spacer(1, 12),
            self._summary(root, fiscal.payments, _totals(fiscal)),
        ]

    def _masthead(self, issuer: etree._Element, document_title: str) -> Table:
        name = issuer.findtext("nombreComercial") or issuer.findtext("razonSocial") or ""
        title = ParagraphStyle(
            "RideMasthead", parent=CELL, fontName="Helvetica-Bold", fontSize=23, leading=28
        )
        long_title = stringWidth(document_title, title.fontName, 18) > MASTHEAD_COLUMNS[-1]
        invoice_title = ParagraphStyle(
            "RideDocumentTitle",
            parent=title,
            alignment=TA_RIGHT,
            fontSize=16 if long_title else 18,
            leading=22,
        )
        number = ParagraphStyle("RideDocumentNumber", parent=AMOUNT, textColor=self._accent)
        document: list[Flowable] = [
            paragraph(document_title, invoice_title),
            paragraph(f"N.º {_serial(issuer)}", number),
        ]
        table = Table(
            [[self._masthead_brand(name, title), document]],
            colWidths=LONG_TITLE_COLUMNS if long_title else MASTHEAD_COLUMNS,
        )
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
        heading = paragraph(text, self._heading_style)
        heading.keepWithNext = True
        return heading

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
        return section_grid(
            self._heading(
                "AGENTE DE RETENCIÓN"
                if issuer.findtext("codDoc") == DocumentFamily.WITHHOLDING
                else "EMISOR"
            ),
            fields,
            [81, 145],
        )

    def _fiscal(
        self, issuer: etree._Element, barcode: Flowable, number: str | None, timestamp: str | None
    ) -> Table:
        environment = (
            "PRUEBAS (CERTIFICACIÓN)" if issuer.findtext("ambiente") == "1" else "PRODUCCIÓN"
        )
        emission_type = issuer.findtext("tipoEmision", "")
        rows: list[list[GridCell]] = [
            field_row("RUC", issuer.findtext("ruc", "")),
            field_row(
                "N.º de factura"
                if issuer.findtext("codDoc") == DocumentFamily.INVOICE
                else "N.º de documento",
                _serial(issuer),
            ),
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

    def _summary(
        self,
        root: etree._Element,
        payment_rows: tuple[RidePayment, ...],
        totals: list[tuple[str, str]],
    ) -> Flowable:
        extras = [
            field_row(field.get("nombre", ""), field.text or "")
            for field in root.findall("infoAdicional/campoAdicional")
        ]
        if not totals:
            return section_grid(self._heading("INFORMACIÓN ADICIONAL"), extras, [130, 381])
        payments = self._payments(payment_rows)
        reason = root.findtext("infoNotaCredito/motivo")
        if reason:
            extras.insert(0, field_row("Motivo", reason))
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
        table = totals_grid(self._heading("TOTALES"), totals, self._accent)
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
    return detail_grid(rows, DETAIL_WIDTHS)


def _detail_row(index: int, line: RideLine) -> list[Paragraph]:
    return [
        paragraph(str(index), CELL),
        paragraph(line.code),
        paragraph(line.description),
        *(paragraph(value, AMOUNT) for value in line.amounts),
    ]
