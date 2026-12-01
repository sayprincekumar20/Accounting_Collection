"""A scanned Customer Information Sheet is not a BIR 2303 (DV-34)."""

from app.reading.classify import classify_text

SHEET = """RARE GLOBAL FOOD TRADING CORPORATION CUSTOMER INFORMATION SHEET
A. CUSTOMER IDENTIFICATION Company Name (Legal Entity) TIN (incl. branch code)
Tax Type VAT BIR Form 2303 attached
C. INVOICING & CREDIT B. CONTACTS FOR INVOICE CONCERNS
F. AUTHORIZED RECEIVERS OF DELIVERY"""

BIR = """REPUBLIKA NG PILIPINAS KAWANIHAN NG RENTAS INTERNAS BIR Form No. 2303 CERTIFICATE OF
REGISTRATION TIN BRANCH CODE NAME OF TAXPAYER TAXPAYER TYPE REVENUE DISTRICT OFFICE"""


def test_scanned_customer_sheet_is_classified_as_the_sheet():
    assert classify_text(SHEET).document_type == "CUSTOMER_INFO_SHEET"


def test_a_real_bir_2303_stays_a_bir_2303():
    assert classify_text(BIR).document_type == "BIR_2303"


def test_tagalog_mayors_permit_is_recognised():
    """Santa Cruz, Laguna permit: Tagalog headings with only '(Mayor's Permit)' in English."""
    text = ("REPUBLIKA NG PILIPINAS LALAWIGAN NG LAGUNA BAYAN NG SANTA CRUZ TANGGAPAN NG PUNONG "
            "BAYAN PERMISO NG PUNONG BAYAN (Mayor's Permit) PANGALAN NG NEGOSYO O KALAKALAN "
            "GW MART CORP. KINATATAYUAN NG NEGOSYO O KALAKALAN Ang PERMISONG ito ay epektibo "
            "hanggang Disyembre 31, 2024")
    assert classify_text(text).document_type == "MAYORS_PERMIT"
    only_tagalog = text.replace("(Mayor's Permit)", "")
    assert classify_text(only_tagalog).document_type == "MAYORS_PERMIT"
