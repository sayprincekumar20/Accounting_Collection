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


def test_a_preview_is_watermarked_and_the_final_pdf_is_not():
    data = data_for([inv("A", 5)])
    assert "PREVIEW" in text_of(render_statement(data, preview=True))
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
