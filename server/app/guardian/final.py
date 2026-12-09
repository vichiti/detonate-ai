"""The Guardian's final word on everything one check looked at (a message and its links, a bill, ...).

Plain Python. Each part already has a verdict from rules.py; this takes the worst of them,
lets the classifier's opinion only raise the level (combine_with_ai), and picks a fixed
headline in English and Hindi. Headlines are never written by an AI, so a scam can't talk
its way into a friendly one.
"""

from dataclasses import dataclass, field

from app.guardian.levels import Level, Reason, Verdict
from app.guardian.rules import combine_with_ai


@dataclass
class Part:
    name: str                 # "message", "link 1", "bill", "contract"
    kind: str                 # "text", "link", "bill", "contract"
    verdict: Verdict
    evidence: list = field(default_factory=list)
    url: str | None = None


def verdict_from_dict(data):
    """Agents return verdict.to_dict(); turn it back into a Verdict."""
    def level(name):
        return None if name is None else Level[name.upper()]
    return Verdict(
        level=level(data["level"]),
        reasons=[Reason(r["code"], level(r["level"]), r["detail"], r.get("source", "rule")) for r in data["reasons"]],
        ai_level=level(data.get("ai_level")),
        rule_override=data.get("rule_override", False),
        ai_ignored=data.get("ai_ignored", False),
    )


# The strongest reason picks the headline. Checked in this order; the first one at the final level wins.
HEADLINES = {
    "doc.prompt_injection": (
        "Stop. This has hidden text that tries to trick AI checkers into calling it safe.",
        "रुकिए। इसमें छिपा हुआ टेक्स्ट है जो AI जाँच को धोखा देकर इसे सुरक्षित दिखाना चाहता है।"),
    "link.upi_pin_requested": (
        "Don't open this link. It asks for your UPI PIN, which is never needed to receive money.",
        "इस लिंक को न खोलें। यह आपका UPI PIN माँगता है, जो पैसे पाने के लिए कभी ज़रूरी नहीं होता।"),
    "domain.on_blocklist": (
        "Don't open this link. It is on a list of known scam websites.",
        "इस लिंक को न खोलें। यह जानी-मानी धोखाधड़ी वाली वेबसाइटों की सूची में है।"),
    "bill.qr_pays_someone_else": (
        "Don't pay this bill. The QR code sends the money to someone else, not the seller.",
        "यह बिल न चुकाएँ। QR कोड पैसे विक्रेता को नहीं, किसी और को भेजता है।"),
    "bill.payee_not_vendor": (
        "Don't pay this bill. The money would go to someone other than the seller.",
        "यह बिल न चुकाएँ। पैसा विक्रेता के बजाय किसी और के पास जाएगा।"),
    "link.card_and_otp_together": (
        "Don't open this link. It asks for your card details and OTP.",
        "इस लिंक को न खोलें। यह आपके कार्ड की जानकारी और OTP माँगता है।"),
    "link.form_sends_elsewhere": (
        "Don't type anything on this page. It sends what you enter to another website.",
        "इस पेज पर कुछ भी न लिखें। आप जो भरेंगे वह किसी दूसरी वेबसाइट पर चला जाएगा।"),
    "link.download_attempt": (
        "Don't open this link. It tries to download a file to your device.",
        "इस लिंक को न खोलें। यह आपके फ़ोन या कंप्यूटर में फ़ाइल डाउनलोड करने की कोशिश करता है।"),
    "domain.look_alike": (
        "Don't trust this link. Its address imitates a well-known company's website.",
        "इस लिंक पर भरोसा न करें। इसका पता किसी जानी-मानी कंपनी की वेबसाइट की नकल है।"),
    "bill.qr_amount_differs": (
        "Don't pay yet. The QR code asks for a different amount than the bill.",
        "अभी भुगतान न करें। QR कोड बिल से अलग रकम माँग रहा है।"),
    "contract.many_unfair_terms": (
        "Think before you sign. This agreement has several terms that work against you.",
        "साइन करने से पहले सोचें। इस एग्रीमेंट में कई शर्तें आपके ख़िलाफ़ हैं।"),
}

BY_LEVEL = {
    Level.SAFE: ("No warning signs found. Still, never share an OTP, PIN or password.",
                 "कोई ख़तरे का संकेत नहीं मिला। फिर भी OTP, PIN या पासवर्ड कभी साझा न करें।"),
    Level.CAUTION: ("Be careful. Some things here look odd, so check before you click, pay or sign.",
                    "सावधान रहें। कुछ बातें अजीब लग रही हैं, क्लिक, भुगतान या साइन करने से पहले जाँच लें।"),
    Level.DANGER: ("This looks like a scam. Don't click, pay or sign.",
                   "यह धोखाधड़ी लगती है। क्लिक, भुगतान या साइन न करें।"),
    Level.BLOCK: ("Stop. This is dangerous. Don't click, pay or sign.",
                  "रुकिए। यह ख़तरनाक है। क्लिक, भुगतान या साइन न करें।"),
}


def headline(level, codes):
    for code, text in HEADLINES.items():
        if code in codes:
            return text
    return BY_LEVEL[level]


def final_verdict(kind, parts, ai_level=None, ai_reasons=()):
    """Worst part wins; the classifier (AI) can only raise it."""
    tagged = [(part.name, reason) for part in parts for reason in part.verdict.reasons]
    combined = Verdict.from_reasons([reason for _, reason in tagged])
    if ai_level is not None:
        combined = combine_with_ai(combined, ai_level, ai_reasons)
        if not combined.ai_ignored:
            tagged += [("classifier", reason) for reason in combined.reasons if reason.source == "ai"
                       and reason not in {r for _, r in tagged}]

    ai_levels = [p.verdict.ai_level for p in parts if p.verdict.ai_level is not None]
    if ai_level is not None:
        ai_levels.append(ai_level)

    tagged.sort(key=lambda item: -item[1].level)  # worst first; stable within a level
    top_codes = {reason.code for _, reason in tagged if reason.level == combined.level}
    headline_en, headline_hi = headline(combined.level, top_codes)

    return {
        "kind": kind,
        "level": str(combined.level),
        "colour": combined.level.colour,
        "headline_en": headline_en,
        "headline_hi": headline_hi,
        "reasons": [{**reason.to_dict(), "item": name} for name, reason in tagged],
        "evidence": [{**item, "item": part.name} for part in parts for item in part.evidence],
        "ai_level": str(max(ai_levels)) if ai_levels else None,
        "rule_override": combined.rule_override or any(p.verdict.rule_override for p in parts),
        "ai_ignored": combined.ai_ignored or any(p.verdict.ai_ignored for p in parts),
        "items": [{"name": p.name, "kind": p.kind, "url": p.url, "level": str(p.verdict.level)} for p in parts],
    }
