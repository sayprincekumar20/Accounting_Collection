"""Draws the statement of account as a PDF: the same content and look as the Google Sheets template used today
(address and VAT line centred, title and as-of date, the orange table with black borders, red OVERDUE, yellow TOTAL).
No Google Drive, no network, nothing sent."""

import io
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.domain.statement import ADDRESS, HEADERS, VAT_LINE

ORANGE = colors.Color(0.965, 0.698, 0.42)
PINK = colors.Color(0.96, 0.8, 0.8)
DARK_RED = colors.Color(0.8, 0, 0)

_BASE = ParagraphStyle("base", fontName="Helvetica", fontSize=8.5, leading=10.5)
_CENTER = ParagraphStyle("center", parent=_BASE, alignment=TA_CENTER)
_RIGHT = ParagraphStyle("right", parent=_BASE, alignment=TA_RIGHT)
_LEFT = ParagraphStyle("left", parent=_BASE, alignment=TA_LEFT, fontSize=10, leading=13)
_HEAD = ParagraphStyle(
    "head", parent=_BASE, alignment=TA_CENTER, fontName="Helvetica-Bold", textColor=colors.white
)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _watermark(canvas: Any, doc: Any) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica-Bold", 90)
    canvas.setFillColor(colors.Color(0.85, 0.85, 0.85, alpha=0.45))
    canvas.translate(letter[0] / 2, letter[1] / 2)
    canvas.rotate(45)
    canvas.drawCentredString(0, 0, "PREVIEW")
    canvas.restoreState()


def render_statement(data: dict[str, Any], *, preview: bool = False) -> bytes:
    """`data` comes from app.domain.statement.statement_data. A preview carries a PREVIEW watermark."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
        title=f"Statement of Account: {data['client_name']}", author="Rare Global Food Trading Corp.",
    )  # fmt: skip
    story: list[Any] = [
        Paragraph(_escape(ADDRESS), _CENTER),
        Spacer(1, 2 * mm),
        Paragraph(_escape(VAT_LINE), _CENTER),
        Spacer(1, 6 * mm),
        Paragraph(
            f"<b>Statement of Account: {_escape(data['client_name'])}</b><br/>As of {data['as_of']}", _LEFT
        ),
        Spacer(1, 4 * mm),
    ]
    width = doc.width
    # Like the Google Sheets template today: the Customer and SI NO. columns are as wide as their longest value
    # (within limits) so ordinary names and invoice numbers do not wrap; the other columns have a fixed width.
    fixed = [52.0, 64.0, 52.0, 62.0, 62.0, 58.0]  # Date, Transaction Type, Due Date, Amount, Balance, Status
    free = width - sum(fixed)

    def widest(key: str, header: str) -> float:
        return (
            max(
                [stringWidth(header, "Helvetica-Bold", 8.5)]
                + [stringWidth(r[key], "Helvetica", 8.5) for r in data["rows"]]
            )
            + 14
        )

    si = min(max(widest("si", "SI NO."), 58.0), 130.0)
    customer = min(max(widest("branch", "Customer"), 90.0), free - si)
    scale = width / (customer + si + sum(fixed))
    col = [customer * scale, si * scale] + [w * scale for w in fixed]
    col = [col[0], col[1], col[2], col[3], col[4], col[5], col[6], col[7]]

    table_rows: list[list[Any]] = [[Paragraph(h, _HEAD) for h in HEADERS]]
    overdue_cells = []
    for i, r in enumerate(data["rows"], start=1):
        table_rows.append(
            [
                Paragraph(_escape(r["branch"]), _CENTER),
                Paragraph(_escape(r["si"]), _CENTER),
                Paragraph(r["date"], _CENTER),
                Paragraph(_escape(r["type"]), _CENTER),
                Paragraph(r["due"], _CENTER),
                Paragraph(r["amount"], _RIGHT),
                Paragraph(r["balance"], _RIGHT),
                Paragraph(f"<b>{r['status']}</b>", ParagraphStyle("st", parent=_CENTER, textColor=DARK_RED) if r["status"] == "OVERDUE" else _CENTER),
            ]
        )  # fmt: skip
        if r["status"] == "OVERDUE":
            overdue_cells.append(i)
    table = Table(table_rows, colWidths=col, repeatRows=1)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
        ("BACKGROUND", (0, 0), (-1, 0), ORANGE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    style += [("BACKGROUND", (7, i), (7, i), PINK) for i in overdue_cells]
    table.setStyle(TableStyle(style))
    story += [table, Spacer(1, 5 * mm)]

    bold_r = ParagraphStyle("br", parent=_RIGHT, fontName="Helvetica-Bold")
    red_r = ParagraphStyle("rr", parent=bold_r, textColor=colors.red)
    totals = Table(
        [
            [Paragraph("OVERDUE", red_r), Paragraph(data["overdue"], red_r)],
            [Paragraph("CURRENT", bold_r), Paragraph(data["current"], bold_r)],
            [Paragraph("TOTAL", bold_r), Paragraph(data["total"], bold_r)],
        ],
        colWidths=[width * 0.12, width * 0.12],
        hAlign="RIGHT",
    )
    totals.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 2), (1, 2), colors.yellow),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    story.append(totals)

    if preview:
        doc.build(story, onFirstPage=_watermark, onLaterPages=_watermark)
    else:
        doc.build(story)
    return buffer.getvalue()
