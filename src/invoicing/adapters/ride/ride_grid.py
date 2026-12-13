from collections.abc import Iterable
from xml.sax.saxutils import escape

from lxml import etree
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Flowable, Paragraph, Table, TableStyle

INK = colors.HexColor("#17182C")
RULE = colors.HexColor("#D5D9E5")
SURFACE = colors.HexColor("#F1F2F9")
ALTERNATE = colors.HexColor("#FAFBFD")
CELL = ParagraphStyle("RideCell", fontName="Helvetica", fontSize=8.3, leading=11, textColor=INK)
LABEL = ParagraphStyle("RideLabel", parent=CELL, fontName="Helvetica-Bold", fontSize=7.7)
AMOUNT = ParagraphStyle("RideAmount", parent=CELL, alignment=TA_RIGHT)
TOTAL_AMOUNT = ParagraphStyle("RideTotal", parent=AMOUNT, fontName="Helvetica-Bold", fontSize=10)

type GridCell = Flowable | str | list[Flowable]


def paragraph(text: str, style: ParagraphStyle = CELL) -> Paragraph:
    return Paragraph(escape(text), style)


def field_row(label: str, value: str) -> list[GridCell]:
    return [paragraph(label, LABEL), paragraph(value)]


def field_rows(root: etree._Element, fields: Iterable[tuple[str, str]]) -> list[list[GridCell]]:
    return [field_row(label, value) for label, field in fields if (value := root.findtext(field))]


def section_grid(
    title: Paragraph,
    rows: list[list[GridCell]],
    widths: list[int],
    *,
    wide_rows: tuple[int, ...] = (),
) -> Table:
    last = len(widths) - 1
    title_row: list[GridCell] = [title, *("" for width in widths[1:])]
    spans = [("SPAN", (0, index), (last, index)) for index in (0, *wide_rows)]
    table = Table([title_row, *rows], colWidths=widths, repeatRows=1, hAlign="LEFT", splitInRow=1)
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.45, RULE),
                ("BACKGROUND", (0, 0), (-1, 0), SURFACE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, 0), 5),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 5),
                *spans,
            ]
        )
    )
    return table


def side_by_side(left: GridCell, right: Flowable, widths: list[int]) -> Table:
    table = Table([[left, "", right]], colWidths=widths, hAlign="LEFT", splitInRow=1)
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    return table
