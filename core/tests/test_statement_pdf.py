import io

from pypdf import PdfReader

from app.domain.common import dumps
from app.domain.statement import ADDRESS, statement_data
from app.services.statement_pdf import render_statement

TODAY = "2026-11-28"


def inv(number, bal, **extra):
    return {
        "invoice_number": number,
        "balance": bal,
        "amount": bal,
        "invoice_date": "2026-10-08",
        "due_date": "2026-10-09",
        "status": "OVERDUE",
        **extra,
    }


def data_for(invoices, name="ZOHO FORM TEST ACCOUNT", excluded=()):
    row = {"client_id": "X___y", "client_name": name, "excluded_invoices_data": "",
           "branches_data": dumps([{"branch_name": name, "invoice_details": dumps(invoices)}])}  # fmt: skip
    return statement_data(row, list(excluded), TODAY)


def text_of(pdf: bytes) -> str:
    """The text of the PDF on one line (a long value that wraps in its cell still reads as one)."""
    return " ".join(" ".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages).split())


def test_the_pdf_has_every_part_of_todays_statement():
    pdf = render_statement(
        data_for(
            [inv("TEst", 10), inv("ONGOING TEST", 300, invoice_date="2026-06-02", due_date="2026-06-02")]
        )
    )
    text = text_of(pdf)
    assert pdf.startswith(b"%PDF") and len(PdfReader(io.BytesIO(pdf)).pages) == 1
    for part in (ADDRESS, "VAT Reg. TIN: 009-006-539-000", "Statement of Account: ZOHO FORM TEST ACCOUNT", "As of 11/28/2026",
                 "Customer", "SI NO.", "Transaction Type", "Due Date", "Amount", "Balance", "Status",
                 "ONGOING TEST", "6/2/2026", "300.00", "TEst", "10/8/2026", "10/9/2026", "OVERDUE", "CURRENT", "TOTAL", "310.00"):  # fmt: skip
        assert part in text, part
    assert text.index("ONGOING TEST") < text.index("TEst")  # oldest first


def test_a_preview_and_the_final_pdf_look_the_same_with_no_preview_mark():
    data = data_for([inv("A", 5)])
    assert "PREVIEW" not in text_of(render_statement(data, preview=True))
    assert "PREVIEW" not in text_of(render_statement(data, preview=False))


def test_unticked_invoices_do_not_appear():
    text = text_of(render_statement(data_for([inv("KEEP-1", 5), inv("DROP-2", 7)], excluded=["DROP-2"])))
    assert "KEEP-1" in text and "DROP-2" not in text and "5.00" in text


def test_special_characters_and_long_names_are_handled():
    text = text_of(
        render_statement(data_for([inv("A&B <1>", 5)], name="MAX'S & SONS <GROUP> " + "VERY LONG NAME " * 6))
    )
    assert "Parañaque" in text and "A&B <1>" in text and "MAX'S & SONS" in text


def test_many_invoices_continue_on_more_pages_with_the_header_repeated():
    pdf = render_statement(data_for([inv(f"INV-{i:03d}", 1) for i in range(80)]))
    pages = PdfReader(io.BytesIO(pdf)).pages
    assert len(pages) >= 2 and "Transaction Type" in pages[1].extract_text()
    assert "TOTAL" in text_of(pdf) and "80.00" in text_of(pdf)


# --- the logo (today's statement has the RARE GLOBAL FOOD logo centred at the top)


def test_the_logo_file_is_there_with_a_transparent_background():
    from PIL import Image

    from app.services import statement_pdf

    assert statement_pdf.LOGO.is_file()
    image = Image.open(statement_pdf.LOGO)
    assert image.size == (473, 180) and image.mode == "RGBA"
    assert image.getpixel((0, 0))[3] == 0  # the corner is transparent, so it sits cleanly on the page


def test_the_pdf_carries_the_logo_above_the_address():
    from pypdf import PdfReader

    pdf = render_statement(data_for([inv("A", 5)]))
    page = PdfReader(io.BytesIO(pdf)).pages[0]
    assert len(page.images) == 2  # the header logo and the faint background logo
    assert text_of(pdf).index("Address:") < text_of(pdf).index("Statement of Account")


def test_a_missing_logo_file_never_stops_a_statement_from_being_made(monkeypatch, tmp_path):
    from pypdf import PdfReader

    from app.services import statement_pdf

    monkeypatch.setattr(statement_pdf, "LOGO", tmp_path / "nothing.png")
    pdf = render_statement(data_for([inv("A", 5)]))
    assert len(PdfReader(io.BytesIO(pdf)).pages[0].images) == 0 and "TOTAL" in text_of(pdf)


def test_the_logo_is_listed_as_package_data_so_the_docker_image_ships_it():
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert "[tool.setuptools.package-data]" in text and "assets/*.png" in text


def test_every_statement_carries_the_rare_logo_as_a_background_and_no_preview_mark(monkeypatch):
    import app.services.statement_pdf as mod

    def images(pdf: bytes) -> int:
        return sum(len(p.images) for p in PdfReader(io.BytesIO(pdf)).pages)

    data = data_for([inv("A", 5)])
    final, preview = render_statement(data, preview=False), render_statement(data, preview=True)
    monkeypatch.setattr(mod, "_rare_mark", lambda canvas: None)
    bare = images(render_statement(data, preview=False))
    assert images(final) == bare + 1 and images(preview) == bare + 1
    assert "PREVIEW" not in text_of(preview) and "PREVIEW" not in text_of(final)


def test_the_file_name_has_the_customer_and_the_date():
    from app.services.statement_pdf import statement_filename

    assert (
        statement_filename("(MANILA WET MARKET) FOUR C'S MEAT TRADING", "11/25/2026")
        == "(MANILA WET MARKET) FOUR C'S MEAT TRADING - Statement - 2026-11-25.pdf"
    )
    assert statement_filename('A/B: "C"?', "1/5/2026") == "A B C - Statement - 2026-01-05.pdf"
