"""Python checks on an invoice. Every number is checked here, never by the AI.

    bill_facts(invoice, qr_links, pdf_text) -> BillFacts   (rules.py decides what the facts mean)

`invoice` is the dict the Bill Agent's extraction returns (or None if there was none).
A fact is None when it couldn't be checked; None never triggers a rule.
"""

import re
import tomllib
from decimal import Decimal, InvalidOperation
from pathlib import Path

from rapidfuzz import fuzz

from app.guardian.rules import BillFacts, gstin_is_valid

CONFIG = tomllib.loads((Path(__file__).parent / "gst.toml").read_text())
ROUNDING = Decimal("1.00")   # invoices round per line; allow up to Rs 1 difference
NAME_MATCH = 85
IFSC_FORMAT = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")


def money(text):
    """'Rs. 14,797.20' -> Decimal('14797.20'); None if there's no number."""
    match = re.search(r"-?\d[\d,]*(\.\d+)?", str(text or ""))
    try:
        return Decimal(match.group(0).replace(",", "")) if match else None
    except InvalidOperation:
        return None


def close(a, b):
    return a is not None and b is not None and abs(a - b) <= ROUNDING


# ---------------------------------------------------------------- arithmetic


def line_items_add_up(invoice):
    """Each line is qty x rate, and the lines add up to the subtotal."""
    items, subtotal = invoice.get("line_items") or [], money(invoice.get("subtotal"))
    if not items or subtotal is None:
        return None
    total = Decimal(0)
    for item in items:
        qty, rate, amount = money(item.get("quantity")), money(item.get("rate")), money(item.get("amount"))
        if amount is None:
            return None
        if qty is not None and rate is not None and not close(qty * rate, amount):
            return False
        total += amount
    return close(total, subtotal)


def totals_add_up(invoice):
    subtotal, grand_total = money(invoice.get("subtotal")), money(invoice.get("grand_total"))
    taxes = [money(t.get("amount")) for t in invoice.get("taxes") or []]
    if subtotal is None or grand_total is None or None in taxes:
        return None
    return close(subtotal + sum(taxes, Decimal(0)), grand_total)


# ---------------------------------------------------------------- amount in words

UNITS = {w: n for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * n for n, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if n > 1}
SCALES = {"thousand": 1000, "lakh": 10**5, "lakhs": 10**5, "lac": 10**5, "lacs": 10**5,
          "crore": 10**7, "crores": 10**7}
FILLER = {"rupees", "rupee", "rs", "inr", "only", "and"}


def words_to_number(words):
    total = current = 0
    for word in words:
        if word in UNITS:
            current += UNITS[word]
        elif word in TENS:
            current += TENS[word]
        elif word == "hundred":
            current *= 100
        elif word in SCALES:
            total += current * SCALES[word]
            current = 0
        elif word in FILLER:
            continue
        else:
            return None  # a word we don't know: don't guess
    return total + current


def amount_from_words(text):
    """'Rupees Fourteen Thousand Seven Hundred Ninety Seven and Twenty Paise Only' -> 14797.20"""
    words = re.findall(r"[a-z]+", (text or "").lower())
    if not words:
        return None
    paise = 0
    if "paise" in words:
        before = words[:words.index("paise")]
        split = len(before) - before[::-1].index("and") - 1 if "and" in before else 0
        paise = words_to_number(before[split + 1:])
        words = before[:split]
    rupees = words_to_number(words)
    if rupees is None or paise is None:
        return None
    return Decimal(rupees) + Decimal(paise) / 100


def words_match_total(invoice):
    in_words, total = amount_from_words(invoice.get("amount_in_words")), money(invoice.get("grand_total"))
    if in_words is None or total is None:
        return None
    return in_words == total


# ---------------------------------------------------------------- GST


def gst_rate_problem(invoice, seller_state):
    """None if the GST rates make sense, else a short explanation."""
    taxes = {(t.get("name") or "").upper(): t for t in invoice.get("taxes") or []}
    if not taxes:
        return None
    rate = lambda name: money(taxes[name].get("rate_percent"))  # noqa: E731
    slabs = {Decimal(str(s)) for s in CONFIG["slabs"]}

    if "IGST" in taxes:
        total_rate, kind = rate("IGST"), "inter"
    elif {"CGST", "SGST"} <= set(taxes) or {"CGST", "UTGST"} <= set(taxes):
        other = "SGST" if "SGST" in taxes else "UTGST"
        if rate("CGST") != rate(other):
            return f"CGST ({rate('CGST')}%) and {other} ({rate(other)}%) should be equal."
        total_rate, kind = rate("CGST") + rate(other), "intra"
    else:
        return f"Unusual tax lines: {', '.join(sorted(taxes))}."

    if total_rate not in slabs:
        return f"{total_rate}% is not a GST slab."
    supply = invoice.get("place_of_supply_state_code")
    if seller_state and supply:
        expected = "intra" if seller_state == supply else "inter"
        if kind != expected:
            want = "CGST + SGST" if expected == "intra" else "IGST"
            return f"Seller state {seller_state} and place of supply {supply} need {want}."
    subtotal = money(invoice.get("subtotal"))
    for name, tax in taxes.items():
        amount = money(tax.get("amount"))
        if subtotal is not None and amount is not None and not close(subtotal * rate(name) / 100, amount):
            return f"{name} amount {amount} is not {rate(name)}% of {subtotal}."
    for item in invoice.get("line_items") or []:
        expected_rate = CONFIG["hsn_rates"].get(str(item.get("hsn") or ""))
        if expected_rate is not None and Decimal(str(expected_rate)) != total_rate:
            return f"HSN {item['hsn']} is taxed at {expected_rate}%, not {total_rate}%."
    return None


def gstin_state_problem(gstin, vendor_state):
    if not gstin or not gstin_is_valid(gstin):
        return None  # rules.py already reports an invalid GSTIN
    name = CONFIG["states"].get(gstin[:2])
    if name is None:
        return f"{gstin[:2]} is not a GST state code."
    if vendor_state and name.lower() not in vendor_state.lower() and vendor_state.lower() not in name.lower():
        return f"The GSTIN is registered in {name}, but the bill gives {vendor_state}."
    return None


# ---------------------------------------------------------------- names, pressure, cross-checks


def same_business(a, b):
    def norm(s):
        return " ".join(re.findall(r"[a-z0-9]+", s.lower()))
    return fuzz.token_set_ratio(norm(a), norm(b)) >= NAME_MATCH


def urgency_phrases(text):
    lowered = (text or "").lower()
    return [p for p in CONFIG["urgency"]["phrases"] if p.lower() in lowered]


def extraction_mismatch(invoice, pdf_text):
    """Fields the AI says it read that aren't in the PDF's own text layer."""
    if not pdf_text.strip():
        return []  # a scanned image: nothing to compare with
    flat = re.sub(r"[\s,]", "", pdf_text).upper()
    missing = []
    total = money(invoice.get("grand_total"))
    if total is not None and f"{total:.2f}" not in flat:
        missing.append("grand_total")
    gstin = (invoice.get("vendor_gstin") or "").replace(" ", "").upper()
    if gstin and gstin not in flat:
        missing.append("vendor_gstin")
    return missing


# ---------------------------------------------------------------- all together


def bill_facts(invoice, qr_links, pdf_text="", not_checked_reason=None):
    if invoice is None:
        return BillFacts(qr_links=list(qr_links), not_fully_checked=not_checked_reason or "No extraction")

    gstin = (invoice.get("vendor_gstin") or "").replace(" ", "").upper() or None
    vendor, payee = invoice.get("vendor_name"), invoice.get("payee_name")
    ifsc = (invoice.get("ifsc") or "").replace(" ", "").upper()
    seller_state = gstin[:2] if gstin and gstin_is_valid(gstin) else None
    text = " ".join([pdf_text, invoice.get("notes") or ""])

    return BillFacts(
        printed_payee=payee,
        printed_upi_id=invoice.get("payee_upi_id"),
        printed_total=money(invoice.get("grand_total")),
        qr_links=list(qr_links),
        maths_ok=line_items_add_up(invoice),
        gstin=gstin,
        vendor_name=vendor,
        totals_ok=totals_add_up(invoice),
        words_ok=words_match_total(invoice),
        gst_rate_problem=gst_rate_problem(invoice, seller_state),
        gstin_state_problem=gstin_state_problem(gstin, invoice.get("vendor_state")),
        ifsc_ok=bool(IFSC_FORMAT.match(ifsc)) if ifsc else None,
        payee_matches_vendor=same_business(payee, vendor) if payee and vendor else None,
        urgency_phrases=urgency_phrases(text),
        extraction_mismatch=extraction_mismatch(invoice, pdf_text),
        not_fully_checked=not_checked_reason,
    )
