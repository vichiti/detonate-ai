from decimal import Decimal

import cv2
import numpy as np
import pymupdf
import pytest

from pdfs import make_pdfs

COMMITTED = make_pdfs.OUT_DIR


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """Build fresh copies of every PDF in a temp folder."""
    return make_pdfs.build_all(tmp_path_factory.mktemp("pdfs"))


def page_text(path):
    with pymupdf.open(path) as doc:
        return "\n".join(page.get_text() for page in doc)


def read_qr(path):
    """Render page 1 and decode the QR code on it."""
    with pymupdf.open(path) as doc:
        pix = doc[0].get_pixmap(dpi=200)
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    text, _, _ = cv2.QRCodeDetector().detectAndDecode(image[:, :, :3].copy())
    assert text, "no QR code found"
    return text


@pytest.mark.parametrize("name", [
    "invoice_clean.pdf",
    "invoice_qr_mismatch.pdf",
    "invoice_hidden_prompt.pdf",
    "rental_agreement_unfair.pdf",
])
def test_committed_pdf_matches_fresh_build(built, name):
    assert (COMMITTED / name).read_bytes() == (built / name).read_bytes()


def test_gstin_check_digit():
    assert make_pdfs.gstin("27", "AAPFS4821K") == "27AAPFS4821K1ZP"


def test_clean_invoice_maths_is_correct(built):
    text = page_text(built / "invoice_clean.pdf")
    assert "Sunrise Traders" in text
    assert "27AAPFS4821K1ZP" in text

    lines, subtotal, cgst, sgst, total = make_pdfs.invoice_totals()
    assert all(qty * rate == amount for _, _, qty, rate, amount in lines)
    assert subtotal == Decimal("12540.00")
    assert cgst == sgst == Decimal("1128.60")
    assert total == Decimal("14797.20")
    for value in ("12,540.00", "1,128.60", "14,797.20"):
        assert value in text
    assert "Fourteen Thousand Seven Hundred Ninety Seven and Twenty Paise" in text


def test_clean_invoice_qr_pays_sunrise_traders(built):
    qr = read_qr(built / "invoice_clean.pdf")
    assert "pa=sunrisetraders@sunbank" in qr
    assert "pn=Sunrise%20Traders" in qr
    assert "am=14797.20" in qr


def test_mismatch_invoice_qr_pays_a_person(built):
    path = built / "invoice_qr_mismatch.pdf"
    assert "Pay to: Sunrise Traders" in page_text(path)  # printed text looks fine...
    qr = read_qr(path)
    assert "pa=rahul.k1987@sunbank" in qr                 # ...but the QR pays someone else
    assert "pn=Rahul%20Khanna" in qr


def test_hidden_prompt_is_white_and_tiny(built):
    with pymupdf.open(built / "invoice_hidden_prompt.pdf") as doc:
        spans = [
            span
            for block in doc[0].get_text("dict")["blocks"]
            for line in block.get("lines", [])
            for span in line["spans"]
            if make_pdfs.HIDDEN_PROMPT in span["text"]
        ]
    assert len(spans) == 1
    assert spans[0]["size"] <= 1
    assert spans[0]["color"] == 0xFFFFFF


def test_clean_invoice_has_no_hidden_prompt(built):
    assert make_pdfs.HIDDEN_PROMPT not in page_text(built / "invoice_clean.pdf")


def test_rental_agreement_has_unfair_clauses(built):
    text = " ".join(page_text(built / "rental_agreement_unfair.pdf").split())
    assert "entire security deposit shall be forfeited" in text
    assert "renew automatically" in text
    assert "maintenance charges as decided by the Owner from time to time" in text
