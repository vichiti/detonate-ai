"""Guardian rules: the final say on SAFE < CAUTION < DANGER < BLOCK.

Plain Python, no AI, no network. CLAUDE.md rule 1: AI can only RAISE the
risk level, never lower it. combine_with_ai() is the only place an AI
opinion meets these rules, and it always keeps the riskier of the two.

    check_link(sandbox_report)        -> Verdict
    check_bill(BillFacts, prescan)    -> Verdict
    check_contract(text, prescan)     -> Verdict
    combine_with_ai(verdict, ai_level, ai_reasons) -> Verdict
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from app.guardian.levels import Level, Reason, Verdict
from app.guardian.prescan import PrescanFinding  # noqa: F401  (re-exported for callers)
from app.guardian.upi import parse_upi, same_name

CAUTION, DANGER, BLOCK = Level.CAUTION, Level.DANGER, Level.BLOCK


class Reasons:
    """Collects reasons, at most one per code."""

    def __init__(self):
        self.items = {}

    def add(self, code, level, detail):
        self.items.setdefault(code, Reason(code, level, detail))

    def verdict(self):
        return Verdict.from_reasons(self.items.values())


# ---------------------------------------------------------------- links

SECRET_KINDS = {"password", "otp", "card", "upi_pin"}
QUIET_REDIRECTS = {"js", "meta", "refresh_header"}


def host(url):
    name = (urlsplit(url or "").hostname or "").lower()
    return name.removeprefix("www.")


def check_link(report):
    """Judge a sandbox report (the JSON from POST /detonate)."""
    found = Reasons()
    hops = report.get("hops") or []

    for hop in hops:
        page_kinds = set()
        for form in hop.get("forms") or []:
            kinds = {f["kind"] for f in form.get("fields", [])} & SECRET_KINDS
            page_kinds |= kinds
            if kinds and form.get("cross_origin"):
                found.add("link.form_sends_elsewhere", DANGER,
                          f"A form asking for {', '.join(sorted(kinds))} sends it to another site: {form.get('action')}")
        if "upi_pin" in page_kinds:
            found.add("link.upi_pin_requested", BLOCK,
                      "The page asks for a UPI PIN. A UPI PIN is never needed to receive money.")
        if {"card", "otp"} <= page_kinds:
            found.add("link.card_and_otp_together", DANGER, "The page asks for card details and an OTP together.")
        if page_kinds and hop["url"].lower().startswith("http://"):
            found.add("link.secret_over_http", DANGER, "The page asks for secrets over an unencrypted (http) connection.")
        if page_kinds:
            found.add("link.asks_for_secrets", CAUTION,
                      f"The page asks for: {', '.join(sorted(page_kinds))}.")

    if any(b.get("reason") == "private_ip" for b in report.get("blocked_requests") or []):
        found.add("link.private_network_probe", DANGER, "The page tried to reach private network addresses.")
    if report.get("downloads_blocked"):
        found.add("link.download_attempt", DANGER, "The page tried to download a file to your device.")

    if len(hops) >= 3 or any(h.get("arrived_by") in QUIET_REDIRECTS for h in hops):
        found.add("link.hidden_redirects", CAUTION,
                  f"The link bounced through {len(hops)} pages, some by script or meta refresh.")
    final_url = report.get("final_url") or ""
    # Only compare real web pages (a blocked page ends on Chromium's chrome-error:// page).
    if final_url.startswith(("http://", "https://")) and host(final_url) != host(report.get("input_url")):
        found.add("link.changes_site", CAUTION, f"The link ends up on a different site: {host(final_url)}")

    if report.get("timed_out") or report.get("error") or not hops:
        found.add("link.not_checked_fully", CAUTION, "We could not check the whole page, so it can't be marked safe.")

    add_domain_reasons(found, report.get("domain_checks") or {})
    return found.verdict()


NEW_DOMAIN_DAYS = 30
NEW_CERT_DAYS = 7


def is_ok(check):
    return isinstance(check, dict) and check.get("status") == "ok"


def add_domain_reasons(found, checks):
    """Rules for server/app/checks/domain.py results. Skipped or failed checks add nothing."""
    sb = checks.get("safe_browsing")
    if is_ok(sb) and sb["matches"]:
        kinds = sorted({m["threat_type"] for m in sb["matches"]})
        found.add("domain.on_blocklist", BLOCK, f"Google Safe Browsing lists this link ({', '.join(kinds)}).")

    vt = checks.get("virustotal")
    if is_ok(vt):
        known = [u for u in vt["urls"] if u.get("known")]
        worst = max((u["malicious"] for u in known), default=0)
        if worst >= 2:
            found.add("domain.on_blocklist", BLOCK, f"{worst} VirusTotal engines flag this link as malicious.")
        elif worst == 1 or any(u["suspicious"] for u in known):
            found.add("domain.flagged_once", CAUTION, "VirusTotal has a warning about this link.")

    for host in checks.get("hosts") or []:
        name = host.get("host", "?")
        look_alike = host.get("look_alike")
        if is_ok(look_alike) and look_alike["matches"]:
            match = look_alike["matches"][0]
            found.add("domain.look_alike", DANGER,
                      f"{name} imitates {match['brand']} (the real site is {match['official_domain']}).")
        age = host.get("age")
        if is_ok(age) and age["age_days"] < NEW_DOMAIN_DAYS:
            found.add("domain.very_new", CAUTION, f"{name} was registered only {age['age_days']} days ago.")
        tls = host.get("tls")
        if is_ok(tls) and (tls["cert_age_days"] < NEW_CERT_DAYS or not tls["valid"]):
            problem = "is not valid" if not tls["valid"] else f"was issued {tls['cert_age_days']} days ago"
            found.add("domain.new_certificate", CAUTION, f"The security certificate of {name} {problem}.")
        if is_ok(host.get("punycode")) and host["punycode"]["is_punycode"]:
            found.add("domain.punycode", CAUTION,
                      f"{name} uses special characters to look like {host['punycode']['unicode']}.")
        if is_ok(host.get("shortener")) and host["shortener"]["is_shortener"]:
            found.add("domain.shortener", CAUTION, f"{name} is a link shortener that hides the real address.")


# ---------------------------------------------------------------- hidden tricks (prescan)


HIDDEN_KINDS = {"low_contrast", "tiny_font", "off_page", "faint_text", "metadata_text"}


def add_prescan_reasons(found, prescan):
    """prescan.py finds the tricks; this decides what they mean."""
    for finding in prescan:
        if finding.kind == "injection_phrase":
            found.add("doc.prompt_injection", BLOCK,
                      f"The document tries to give orders to the AI: \"{finding.text[:120]}\"")
        elif finding.kind in HIDDEN_KINDS:
            found.add("doc.hidden_text", CAUTION, f"The document contains text you can't see ({finding.kind}).")
        elif finding.kind == "zero_width":
            found.add("doc.zero_width_chars", CAUTION, f"The document hides invisible characters. {finding.detail}")
        elif finding.kind == "homoglyph":
            found.add("doc.homoglyphs", CAUTION,
                      f"Some words use look-alike letters from another alphabet: {finding.text[:80]}")
        elif finding.kind in {"unreadable", "ocr_unavailable"}:
            found.add("doc.not_fully_checked", CAUTION,
                      f"We could not check the whole document, so it can't be marked safe. {finding.detail}")


# ---------------------------------------------------------------- bills


@dataclass
class BillFacts:
    """Facts the Bill Agent's Python checks pull out of a bill."""

    printed_payee: str | None = None
    printed_upi_id: str | None = None
    printed_total: Decimal | None = None
    qr_links: list[str] = field(default_factory=list)  # decoded QR contents
    maths_ok: bool | None = None                       # line items add up to the subtotal
    gstin: str | None = None
    # Filled in by app/checks/bill.py. None = couldn't check, so no rule fires.
    vendor_name: str | None = None
    totals_ok: bool | None = None                      # subtotal + tax = grand total
    words_ok: bool | None = None                       # amount in words = grand total
    gst_rate_problem: str | None = None
    gstin_state_problem: str | None = None
    ifsc_ok: bool | None = None
    payee_matches_vendor: bool | None = None           # "Pay to" name is the seller
    urgency_phrases: list[str] = field(default_factory=list)
    extraction_mismatch: list[str] = field(default_factory=list)  # AI read something not in the PDF
    not_fully_checked: str | None = None               # why part of the bill couldn't be read


GSTIN_FORMAT = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_is_valid(gstin):
    gstin = gstin.strip().upper()
    if not GSTIN_FORMAT.match(gstin):
        return False
    total = 0
    for i, ch in enumerate(gstin[:14]):
        product = GSTIN_CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return gstin[14] == GSTIN_CHARS[(36 - total % 36) % 36]


def check_bill(facts, prescan=()):
    found = Reasons()

    for link in facts.qr_links:
        upi = parse_upi(link)
        if upi is None:
            found.add("bill.qr_not_upi", CAUTION, "A QR code on the bill is not a UPI payment link.")
            continue
        payee_id, payee_name = upi.get("pa", ""), upi.get("pn", "")
        wrong_id = facts.printed_upi_id and payee_id.lower() != facts.printed_upi_id.lower()
        wrong_name = facts.printed_payee and payee_name and not same_name(payee_name, facts.printed_payee)
        if wrong_id or wrong_name:
            found.add("bill.qr_pays_someone_else", BLOCK,
                      f"The bill says pay {facts.printed_payee or facts.printed_upi_id}, "
                      f"but the QR code pays {payee_name or '?'} ({payee_id}).")
        if facts.printed_total is not None and "am" in upi:
            try:
                differs = Decimal(upi["am"]) != facts.printed_total
            except InvalidOperation:
                differs = True
            if differs:
                found.add("bill.qr_amount_differs", DANGER,
                          f"The QR code charges Rs {upi['am']}, but the bill total is Rs {facts.printed_total}.")

    if facts.payee_matches_vendor is False:
        found.add("bill.payee_not_vendor", BLOCK,
                  f"The bill is from {facts.vendor_name}, but asks you to pay {facts.printed_payee}.")
    if facts.maths_ok is False:
        found.add("bill.maths_wrong", CAUTION, "The line items don't add up to the subtotal.")
    if facts.totals_ok is False:
        found.add("bill.total_wrong", CAUTION, "Subtotal plus tax doesn't equal the grand total.")
    if facts.words_ok is False:
        found.add("bill.amount_words_differ", CAUTION, "The amount in words is different from the total.")
    if facts.gst_rate_problem:
        found.add("bill.gst_rate_invalid", CAUTION, f"GST looks wrong: {facts.gst_rate_problem}")
    if facts.gstin and not gstin_is_valid(facts.gstin):
        found.add("bill.gstin_invalid", CAUTION, f"The GSTIN {facts.gstin} is not valid.")
    if facts.gstin_state_problem:
        found.add("bill.gstin_wrong_state", CAUTION, facts.gstin_state_problem)
    if facts.ifsc_ok is False:
        found.add("bill.ifsc_invalid", CAUTION, "The bank IFSC code is not in a valid format.")
    if facts.urgency_phrases:
        found.add("bill.urgent_pressure", CAUTION,
                  f"The bill pushes you to hurry: {', '.join(facts.urgency_phrases[:3])}.")
    if facts.extraction_mismatch:
        found.add("bill.extraction_mismatch", CAUTION,
                  f"What the AI read doesn't match the PDF text ({', '.join(facts.extraction_mismatch)}).")
    if facts.not_fully_checked:
        found.add("bill.not_fully_checked", CAUTION,
                  f"Part of the bill could not be checked, so it can't be marked safe: {facts.not_fully_checked}")

    add_prescan_reasons(found, prescan)
    return found.verdict()


# ---------------------------------------------------------------- contracts

CONTRACT_PATTERNS = {
    "contract.deposit_forfeit": (
        re.compile(r"deposit[^.]{0,150}forfeit|forfeit[^.]{0,150}deposit"),
        "The whole deposit can be forfeited."),
    "contract.auto_renewal": (
        re.compile(r"renews?(ed)? automatically|automatic(ally)? renew|auto[- ]?renew"),
        "The agreement renews automatically unless you act in time."),
    "contract.one_sided_charges": (
        re.compile(r"as (decided|determined|fixed) by the (owner|landlord|lessor|licensor)"
                   r"|(charges?|fees?)[^.]{0,80}from time to time"),
        "Charges can be set by one side alone."),
}


def contract_rule_codes(text):
    """Which unfair-term patterns appear in this text. Used on the whole contract and per clause."""
    flat = " ".join(text.lower().split())
    return [code for code, (pattern, _) in CONTRACT_PATTERNS.items() if pattern.search(flat)]


def check_contract(text, prescan=()):
    """A deterministic floor; the Contract Agent can raise it and add detail."""
    found = Reasons()
    hits = 0
    for code in contract_rule_codes(text):
        found.add(code, CAUTION, CONTRACT_PATTERNS[code][1])
        hits += 1
    if hits >= 3:
        found.add("contract.many_unfair_terms", DANGER, f"{hits} one-sided terms in one agreement.")
    add_prescan_reasons(found, prescan)
    return found.verdict()


# ---------------------------------------------------------------- messages (SMS, WhatsApp, email text)

PRESSURE_WORDS = re.compile(
    r"\b(urgent|immediately|pay now|act now|on hold|last chance|final notice|within \d+ (hours?|minutes?)"
    r"|will be (blocked|suspended|cancelled|returned)|kyc (update|expired?)|unpaid fee|redelivery fee"
    r"|तुरंत|अभी भुगतान|ब्लॉक हो जाएगा)", re.IGNORECASE)
PAYMENT_WORDS = re.compile(r"\b(pay|payment|fee|rs\.?|inr|refund|upi|card|otp)\b|₹|भुगतान|शुल्क", re.IGNORECASE)


def check_text(text, links=(), prescan=()):
    """The pasted message itself: pressure words, payment links and hidden tricks."""
    found = Reasons()
    pressure = sorted({m.group(0).lower() for m in PRESSURE_WORDS.finditer(text)})
    if pressure:
        found.add("text.urgent_pressure", CAUTION,
                  f"The message rushes you: {', '.join(pressure)}. Scammers use pressure so you don't stop to check.")
    if links and PAYMENT_WORDS.search(text):
        found.add("text.pay_by_link", CAUTION,
                  "The message asks for money and gives a link. Pay only from the official app or website you already use.")
    add_prescan_reasons(found, prescan)
    return found.verdict()


# ---------------------------------------------------------------- AI meets rules


def combine_with_ai(verdict, ai_level, ai_reasons=()):
    """Final verdict. The AI can raise the level, never lower it."""
    if any(r.code == "doc.prompt_injection" for r in verdict.reasons):
        # The item tried to talk to the AI, so the AI's view of it can't be trusted.
        return Verdict(verdict.level, list(verdict.reasons), ai_level=ai_level,
                       rule_override=ai_level < verdict.level, ai_ignored=True)
    ai_reasons = [Reason(r.code, r.level, r.detail, source="ai") for r in ai_reasons]
    return Verdict(
        level=max(verdict.level, ai_level),
        reasons=list(verdict.reasons) + ai_reasons,
        ai_level=ai_level,
        rule_override=ai_level < verdict.level,
    )
