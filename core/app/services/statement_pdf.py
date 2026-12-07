"""Draws the statement of account as a PDF: the same content and look as the Google Sheets template used today
(logo and address centred at the top, serif type, title and as-of date, the orange table with black borders, red
OVERDUE, yellow TOTAL). No Google Drive, no network, nothing sent."""

import io
import re
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.domain.statement import ADDRESS, HEADERS, VAT_LINE

LOGO = (
    Path(__file__).resolve().parents[1] / "assets" / "logo.png"
)  # the RARE GLOBAL FOOD logo, as on today's PDF
LOGO_SIZE = (104.0, 51.0)  # points, as placed on today's statement

ORANGE = colors.Color(0.965, 0.698, 0.42)
PINK = colors.Color(0.96, 0.8, 0.8)
DARK_RED = colors.Color(0.8, 0, 0)

FONT, FONT_BOLD = "Times-Roman", "Times-Bold"  # the template's font (Times New Roman)
SIZE = 8.5

_BASE = ParagraphStyle("base", fontName=FONT, fontSize=SIZE, leading=SIZE + 2)
_CENTER = ParagraphStyle("center", parent=_BASE, alignment=TA_CENTER)
_RIGHT = ParagraphStyle("right", parent=_BASE, alignment=TA_RIGHT)
_TITLE = ParagraphStyle("title", parent=_BASE, alignment=TA_LEFT, fontSize=9.5, leading=12.5)
_HEAD = ParagraphStyle("head", parent=_BASE, alignment=TA_CENTER, fontName=FONT_BOLD, textColor=colors.white)
_OVERDUE = ParagraphStyle("overdue", parent=_CENTER, fontName=FONT_BOLD, textColor=DARK_RED)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def statement_filename(client_name: str, as_of: str) -> str:
    """'<customer> - Statement - YYYY-MM-DD.pdf' (as_of is M/D/YYYY, as printed on the statement)."""
    month, day, year = (int(x) for x in as_of.split("/"))
    name = re.sub(r'[\\/:*?"<>|]+', " ", client_name)
    return f"{' '.join(name.split())} - Statement - {year:04d}-{month:02d}-{day:02d}.pdf"


def _rare_mark(canvas: Any) -> None:
    """The Rare logo as a faint diagonal background on every statement, preview or final."""
    if not LOGO.is_file():
        return
    canvas.saveState()
    canvas.setFillAlpha(0.1)
    canvas.translate(letter[0] / 2, letter[1] / 2)
    canvas.rotate(45)
    w, h = 420.0, 420.0 * 180 / 473
    canvas.drawImage(str(LOGO), -w / 2, -h / 2 + 40, width=w, height=h, mask="auto")
    canvas.restoreState()


def _preview_mark(canvas: Any) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica-Bold", 90)
    canvas.setFillColor(colors.Color(0.85, 0.85, 0.85, alpha=0.45))
    canvas.translate(letter[0] / 2, letter[1] / 2)
    canvas.rotate(45)
    canvas.drawCentredString(0, -100, "PREVIEW")
    canvas.restoreState()


def _background(preview: bool) -> Any:
    def draw(canvas: Any, doc: Any) -> None:
        _rare_mark(canvas)
        if preview:
            _preview_mark(canvas)

    return draw


def render_statement(data: dict[str, Any], *, preview: bool = False) -> bytes:
    """`data` comes from app.domain.statement.statement_data. Every statement has a RARE background; a preview also says PREVIEW."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=letter, leftMargin=86, rightMargin=49, topMargin=50, bottomMargin=46,
        title=f"Statement of Account: {data['client_name']}", author="Rare Global Food Trading Corp.",
    )  # fmt: skip
    story: list[Any] = [Spacer(1, 17)]
    if LOGO.is_file():
        story += [Image(str(LOGO), width=LOGO_SIZE[0], height=LOGO_SIZE[1], hAlign="CENTER"), Spacer(1, 13)]
    story += [
        Paragraph(_escape(ADDRESS), _CENTER),
        Spacer(1, 3),
        Paragraph(_escape(VAT_LINE), _CENTER),
        Spacer(1, 6),
        Paragraph(f"Statement of Account: {_escape(data['client_name'])}<br/>As of {data['as_of']}", _TITLE),
        Spacer(1, 6),
    ]
    width = doc.width

    # Like the Google Sheets template today: the Customer and SI NO. columns are as wide as their longest value
    # (within limits); the other columns have a fixed width.
    fixed = [46.0, 58.0, 46.0, 54.0, 54.0, 52.0]  # Date, Transaction Type, Due Date, Amount, Balance, Status
    free = width - sum(fixed)

    def widest(key: str, header: str) -> float:
        return (
            max(
                [stringWidth(header, FONT_BOLD, SIZE)]
                + [stringWidth(r[key], FONT, SIZE) for r in data["rows"]]
            )
            + 14
        )

    si = min(max(widest("si", "SI NO."), 48.0), 130.0)
    customer = min(max(widest("branch", "Customer"), 70.0), max(free - si, 70.0))
    scale = width / (customer + si + sum(fixed))
    col = [customer * scale, si * scale] + [w * scale for w in fixed]

    table_rows: list[list[Any]] = [[Paragraph(h, _HEAD) for h in HEADERS]]
    overdue_rows = []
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
                Paragraph(r["status"], _OVERDUE if r["status"] == "OVERDUE" else _CENTER),
            ]
        )  # fmt: skip
        if r["status"] == "OVERDUE":
            overdue_rows.append(i)
    table = Table(table_rows, colWidths=col, repeatRows=1)
    style = [
        ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
        ("BACKGROUND", (0, 0), (-1, 0), ORANGE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]
    style += [("BACKGROUND", (7, i), (7, i), PINK) for i in overdue_rows]
    table.setStyle(TableStyle(style))
    story += [table, Spacer(1, 6)]

    bold_r = ParagraphStyle("br", parent=_RIGHT, fontName=FONT_BOLD)
    red_r = ParagraphStyle("rr", parent=bold_r, textColor=colors.red)
    totals = Table(
        [
            [Paragraph("OVERDUE", red_r), Paragraph(data["overdue"], red_r)],
            [Paragraph("CURRENT", bold_r), Paragraph(data["current"], bold_r)],
            [Paragraph("TOTAL", bold_r), Paragraph(data["total"], bold_r)],
        ],
        colWidths=[width * 0.13, width * 0.13],
        hAlign="RIGHT",
    )
    totals.setStyle(TableStyle([("BACKGROUND", (0, 2), (1, 2), colors.yellow), ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))  # fmt: skip
    story.append(totals)

    doc.build(story, onFirstPage=_background(preview), onLaterPages=_background(preview))
    return buffer.getvalue()
