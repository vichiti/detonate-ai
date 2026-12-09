"""app/checks/bill.py: every Python check on an invoice, pass and fail. No AI, no network."""

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.checks.bill import amount_from_words, bill_facts, money
from app.guardian.levels import Level
from app.guardian.rules import check_bill

EXTRACTION = json.loads((Path(__file__).parent / "fixtures" / "sunrise_invoice_extraction.json").read_text())
QR_OK = "upi://pay?pa=sunrisetraders@sunbank&pn=Sunrise%20Traders&am=14797.20&cu=INR"


def invoice(**changes):
    data = copy.deepcopy(EXTRACTION)
    data.update(changes)
    return data


def verdict_for(data, qr=(QR_OK,), pdf_text=""):
    return check_bill(bill_facts(data, list(qr), pdf_text))


def codes(verdict):
    return {r.code for r in verdict.reasons}


def test_demo_invoice_passes_every_check():
    verdict = verdict_for(invoice())
    assert verdict.level == Level.SAFE
    assert verdict.reasons == []


# ---------------------------------------------------------------- arithmetic


def test_money_parsing():
    assert money("Rs. 14,797.20") == Decimal("14797.20")
    assert money("₹420") == Decimal("420")
    assert money(None) is None and money("n/a") is None


def test_line_amount_not_qty_times_rate():
    items = copy.deepcopy(EXTRACTION["line_items"])
    items[0]["amount"] = "7,900.00"
    assert codes(verdict_for(invoice(line_items=items, subtotal="13,540.00"))) >= {"bill.maths_wrong"}


def test_lines_dont_add_up_to_subtotal():
    assert "bill.maths_wrong" in codes(verdict_for(invoice(subtotal="13,540.00")))


def test_subtotal_plus_tax_is_not_total():
    verdict = verdict_for(invoice(grand_total="15,797.20"), qr=())
    assert "bill.total_wrong" in codes(verdict)
    assert verdict.level == Level.CAUTION


def test_rounding_by_a_paisa_is_fine():
    assert verdict_for(invoice(grand_total="14,797.21", amount_in_words=None), qr=()).level == Level.SAFE


def test_missing_numbers_mean_not_checked_not_failed():
    facts = bill_facts(invoice(subtotal=None, grand_total=None), [])
    assert facts.maths_ok is None and facts.totals_ok is None


# ---------------------------------------------------------------- amount in words


@pytest.mark.parametrize("words, amount", [
    ("Rupees Fourteen Thousand Seven Hundred Ninety Seven and Twenty Paise Only", "14797.20"),
    ("Rupees One Lakh Twenty Five Thousand Only", "125000"),
    ("Two Crore Five Lakh Ninety-Nine Thousand Rupees Only", "20599000"),
    ("Rupees Four Hundred and Five Only", "405"),
    ("INR Eighteen Rupees and Five Paise", "18.05"),
])
def test_amount_from_words(words, amount):
    assert amount_from_words(words) == Decimal(amount)


def test_unknown_words_are_not_guessed():
    assert amount_from_words("Rupees Fourteen Grand Only") is None


def test_amount_in_words_differs():
    words = "Rupees Forty One Thousand Seven Hundred Ninety Seven and Twenty Paise Only"
    assert codes(verdict_for(invoice(amount_in_words=words))) == {"bill.amount_words_differ"}


# ---------------------------------------------------------------- GST


def taxes(*lines):
    subtotal = Decimal("12540.00")
    return [{"name": name, "rate_percent": str(rate), "amount": str(subtotal * Decimal(str(rate)) / 100)}
            for name, rate in lines]


@pytest.mark.parametrize("tax_lines, problem", [
    ((("CGST", 7), ("SGST", 7)), "not a GST slab"),
    ((("CGST", 9), ("SGST", 6)), "should be equal"),
    ((("IGST", 18),), "need CGST + SGST"),          # seller and buyer both in Maharashtra
    ((("VAT", 18),), "Unusual tax lines"),
])
def test_gst_problems(tax_lines, problem):
    data = invoice(taxes=taxes(*tax_lines))
    facts = bill_facts(data, [])
    assert problem in facts.gst_rate_problem
    assert "bill.gst_rate_invalid" in codes(check_bill(facts))


def test_inter_state_needs_igst():
    data = invoice(place_of_supply_state_code="29")
    assert "need IGST" in bill_facts(data, []).gst_rate_problem


def test_igst_for_inter_state_is_fine():
    data = invoice(place_of_supply_state_code="29", taxes=taxes(("IGST", 18)))
    assert bill_facts(data, []).gst_rate_problem is None


def test_tax_amount_not_matching_rate():
    lines = copy.deepcopy(EXTRACTION["taxes"])
    lines[0]["amount"] = "1,500.00"
    assert "is not 9" in bill_facts(invoice(taxes=lines), []).gst_rate_problem


def test_hsn_rate_from_config():
    data = invoice(taxes=taxes(("CGST", 2.5), ("SGST", 2.5)))  # 5% is a real slab, but not for HSN 9403
    assert "HSN 9403 is taxed at 18%" in bill_facts(data, []).gst_rate_problem


# ---------------------------------------------------------------- GSTIN, IFSC


def test_bad_gstin_checksum():
    assert "bill.gstin_invalid" in codes(verdict_for(invoice(vendor_gstin="27AAPFS4821K1ZQ")))


def test_gstin_state_differs_from_address():
    verdict = verdict_for(invoice(vendor_state="Karnataka"))
    assert codes(verdict) == {"bill.gstin_wrong_state"}
    assert "registered in Maharashtra" in verdict.reasons[0].detail


@pytest.mark.parametrize("ifsc, ok", [("SUNB0001234", True), ("sunb0001234", True),
                                      ("SUNB1001234", False), ("SUN0001234", False)])
def test_ifsc_format(ifsc, ok):
    facts = bill_facts(invoice(ifsc=ifsc), [])
    assert facts.ifsc_ok is ok
    assert ("bill.ifsc_invalid" in codes(check_bill(facts))) is (not ok)


# ---------------------------------------------------------------- payee, urgency, AI cross-check


@pytest.mark.parametrize("payee", ["Sunrise Traders", "SUNRISE TRADERS", "M/s Sunrise Traders", "Sunrise Traders Pvt"])
def test_payee_is_the_vendor(payee):
    assert bill_facts(invoice(payee_name=payee), []).payee_matches_vendor is True


def test_payee_is_someone_else():
    verdict = verdict_for(invoice(payee_name="Rahul Khanna"), qr=())
    assert codes(verdict) == {"bill.payee_not_vendor"}
    assert verdict.level == Level.BLOCK


def test_qr_pays_someone_else():
    qr = "upi://pay?pa=rahul.k1987@sunbank&pn=Rahul%20Khanna&am=14797.20&cu=INR"
    verdict = verdict_for(invoice(), qr=[qr])
    assert codes(verdict) == {"bill.qr_pays_someone_else"}
    assert verdict.level == Level.BLOCK


def test_qr_amount_differs():
    qr = QR_OK.replace("14797.20", "41797.20")
    assert codes(verdict_for(invoice(), qr=[qr])) == {"bill.qr_amount_differs"}


@pytest.mark.parametrize("notes", ["FINAL NOTICE: pay within 24 hours to avoid disconnection",
                                   "कृपया तुरंत भुगतान करें"])
def test_urgency_words(notes):
    verdict = verdict_for(invoice(notes=notes))
    assert codes(verdict) == {"bill.urgent_pressure"}


def test_ai_read_a_total_not_in_the_pdf():
    pdf_text = "Sunrise Traders GSTIN: 27AAPFS4821K1ZP Grand Total (Rs.) 14,797.20"
    assert bill_facts(invoice(), [], pdf_text).extraction_mismatch == []
    facts = bill_facts(invoice(grand_total="1,479.72", amount_in_words=None), [], pdf_text)
    assert facts.extraction_mismatch == ["grand_total"]
    assert "bill.extraction_mismatch" in codes(check_bill(facts))


def test_scanned_bill_has_nothing_to_cross_check():
    assert bill_facts(invoice(), [], pdf_text="").extraction_mismatch == []


def test_no_extraction_is_not_fully_checked():
    verdict = check_bill(bill_facts(None, [QR_OK], not_checked_reason="skipped: no ANTHROPIC_API_KEY"))
    assert codes(verdict) == {"bill.not_fully_checked"}
    assert verdict.level == Level.CAUTION
