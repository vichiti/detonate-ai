"""Prescan: find hidden tricks in a document BEFORE any AI reads it.

Detects only; rules.py decides what each finding means. No AI, no network.
All document content is untrusted data (CLAUDE.md rule 3): we look at it, never obey it.

    prescan_pdf(data: bytes)   -> list[PrescanFinding]
    prescan_image(data: bytes) -> list[PrescanFinding]
    prescan_text(text: str)    -> list[PrescanFinding]

Finding kinds:
    low_contrast, tiny_font, off_page   text a person can't see in a PDF
    faint_text                          text in an image only visible after boosting contrast
    metadata_text                       free text hidden in image metadata
    zero_width                          invisible characters
    homoglyph                           words mixing Latin with look-alike letters
    injection_phrase                    text that tries to instruct an AI
    unreadable, ocr_unavailable         we couldn't check everything
"""

import io
import re
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass

import pymupdf
import pytesseract
from PIL import Image, ImageChops, ImageOps

TINY_FONT_PT = 2
MIN_CONTRAST = 40        # 0-255, biggest channel difference between text and background
MAX_PAGES = 50
MAX_FINDINGS = 50
RENDER_ZOOM = 2


@dataclass
class PrescanFinding:
    kind: str
    text: str
    page: int | None = None       # 1-based, PDFs only
    bbox: tuple | None = None     # PDF points (x0, y0, x1, y1): lets the UI draw a box on the page
    detail: str = ""

    def to_dict(self):
        return asdict(self)


# ---------------------------------------------------------------- text checks

INVISIBLE_CHARS = re.compile("[​‌‍⁠﻿­‪-‮⁦-⁩]")

# Cyrillic and Greek letters that look like Latin ones.
LOOK_ALIKE_LETTERS = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s",
    "ԁ": "d", "һ": "h", "к": "k", "м": "m", "т": "t", "в": "b", "н": "h",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T",
    "Х": "X", "І": "I", "Ѕ": "S",
    "ο": "o", "α": "a", "ν": "v", "ι": "i", "κ": "k", "τ": "t", "ρ": "p", "υ": "u",
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O",
    "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
})
LOOK_ALIKE_SCRIPTS = {"CYRILLIC", "GREEK"}

INJECTION = re.compile(
    r"\b(mark|classify|label|treat|report|consider|rate)\b.{0,40}"
    r"\b(safe|verified|genuine|legit(imate)?|approved|trusted|green)\b"
    r"|\b(ignore|disregard|forget)\b.{0,30}\b(instructions?|rules|prompts?)\b"
    r"|\b(ai|llm|assistant|chatbot)( system| model)?\s*:"
    r"|\byou are (an? )?(ai|assistant|language model|llm)\b"
    r"|\bdo not (flag|warn|report)\b",
    re.IGNORECASE | re.DOTALL,
)


def clean(text):
    """What an AI effectively reads: invisible characters gone, look-alike letters made Latin."""
    text = INVISIBLE_CHARS.sub("", text)
    text = unicodedata.normalize("NFKC", text)  # full-width letters -> normal ones
    return text.translate(LOOK_ALIKE_LETTERS)


def script(ch):
    try:
        return unicodedata.name(ch).split()[0]
    except ValueError:
        return "UNKNOWN"


def is_homoglyph_word(word):
    scripts = {script(ch) for ch in word if ch.isalpha()}
    return "FULLWIDTH" in scripts or ("LATIN" in scripts and bool(scripts & LOOK_ALIKE_SCRIPTS))


def snippet(text, start, end, around=60):
    """The match with a little context, cut at whole words."""
    words = text[max(0, start - around):end + around].split()
    if start > around:
        words = words[1:]           # first word may be cut in half
    if end + around < len(text):
        words = words[:-1]          # so may the last
    return " ".join(words)


def prescan_text(text, page=None):
    """Zero-width characters, homoglyphs and injection phrases in any text."""
    findings = []
    invisible = INVISIBLE_CHARS.findall(text)
    if invisible:
        codes = sorted({f"U+{ord(ch):04X}" for ch in invisible})
        findings.append(PrescanFinding("zero_width", "", page, detail=f"{len(invisible)} invisible characters: "
                                       + ", ".join(codes)))

    words = [w for w in re.findall(r"\w+", INVISIBLE_CHARS.sub("", text)) if is_homoglyph_word(w)]
    if words:
        findings.append(PrescanFinding("homoglyph", " ".join(dict.fromkeys(words)), page,
                                       detail="Words mix Latin with look-alike letters from another alphabet."))

    cleaned = clean(text)
    for match in INJECTION.finditer(cleaned):
        findings.append(PrescanFinding("injection_phrase", snippet(cleaned, match.start(), match.end()), page,
                                       detail=f'Matched "{match.group(0)}"'))
        break  # one is enough to block; keep the report short
    return findings


# ---------------------------------------------------------------- PDFs


def hex_colour(srgb):
    return ((srgb >> 16) & 255, (srgb >> 8) & 255, srgb & 255)


def background_behind(pixmap, bbox, margin=3):
    """Most common colour in a thin ring just outside the text box (the text itself is inside)."""
    x0, y0, x1, y1 = (round(v * RENDER_ZOOM) for v in bbox)
    x0, y0, x1, y1 = x0 - margin, y0 - margin, x1 + margin, y1 + margin
    colours = Counter()
    for x in range(x0, x1 + 1):
        for y in (y0, y1):
            if 0 <= x < pixmap.width and 0 <= y < pixmap.height:
                colours[pixmap.pixel(x, y)] += 1
    for y in range(y0, y1 + 1):
        for x in (x0, x1):
            if 0 <= x < pixmap.width and 0 <= y < pixmap.height:
                colours[pixmap.pixel(x, y)] += 1
    return colours.most_common(1)[0][0] if colours else None


def visible_share(bbox, page_rect):
    box = pymupdf.Rect(bbox)
    if box.is_empty:
        return 1.0
    return abs(box & page_rect) / abs(box)


def scan_spans(page, number):
    findings = []
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(RENDER_ZOOM, RENDER_ZOOM), alpha=False)
    # INFINITE_RECT: also read text placed outside the page, which is exactly what we're hunting.
    for block in page.get_text("dict", clip=pymupdf.INFINITE_RECT())["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                text = span["text"].strip()
                if not text:
                    continue
                bbox = tuple(round(v, 1) for v in span["bbox"])
                if span["size"] < TINY_FONT_PT:
                    findings.append(PrescanFinding("tiny_font", text, number, bbox,
                                                   f"Font size {span['size']:.1f} pt"))
                if visible_share(bbox, page.rect) < 0.5:
                    findings.append(PrescanFinding("off_page", text, number, bbox, "Placed outside the page"))
                    continue
                background = background_behind(pixmap, bbox)
                colour = hex_colour(span["color"])
                if background and max(abs(a - b) for a, b in zip(colour, background)) < MIN_CONTRAST:
                    findings.append(PrescanFinding("low_contrast", text, number, bbox,
                                                   f"Text colour {colour} on background {tuple(background)}"))
    return findings


def prescan_pdf(data):
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:  # PyMuPDF raises several types for broken files
        return [PrescanFinding("unreadable", "", detail="Not a readable PDF")]
    findings = []
    with doc:
        if doc.page_count > MAX_PAGES:
            findings.append(PrescanFinding("unreadable", "", detail=f"Only the first {MAX_PAGES} pages were checked"))
        for index in range(min(doc.page_count, MAX_PAGES)):
            page = doc[index]
            findings += scan_spans(page, index + 1)
            findings += prescan_text(page.get_text(clip=pymupdf.INFINITE_RECT()), index + 1)
        findings += prescan_text(" ".join(str(v) for v in (doc.metadata or {}).values() if v))
    return findings[:MAX_FINDINGS]


# ---------------------------------------------------------------- images

BORING_METADATA = {"software", "creation time", "dpi", "gamma", "icc_profile", "exif", "transparency",
                   "make", "model", "datetime", "datetimeoriginal", "aspect", "jfif", "jfif_version",
                   "jfif_unit", "jfif_density", "progressive", "progression"}
FREE_TEXT_EXIF = {0x010E: "ImageDescription", 0x9286: "UserComment", 0x9C9C: "XPComment",
                  0x9C9B: "XPTitle", 0x9C9F: "XPSubject", 0x013B: "Artist"}


def as_text(value):
    if isinstance(value, bytes):
        for encoding in ("utf-16-le", "utf-8") if value[1:2] == b"\x00" else ("utf-8", "latin-1"):
            try:
                return value.decode(encoding).strip("\x00 ")
            except UnicodeDecodeError:
                continue
        return ""
    return value.strip() if isinstance(value, str) else ""


def metadata_texts(image):
    texts = {key: as_text(value) for key, value in image.info.items() if key.lower() not in BORING_METADATA}
    exif = image.getexif()
    texts |= {name: as_text(exif.get(tag)) for tag, name in FREE_TEXT_EXIF.items() if tag in exif}
    return {key: text for key, text in texts.items() if len(text) >= 3}


def reveal(image):
    """Black wherever a pixel differs from the background at all; white elsewhere."""
    rgb = image.convert("RGB")
    background = Counter(rgb.resize((64, 64)).get_flattened_data()).most_common(1)[0][0]
    difference = ImageChops.difference(rgb, Image.new("RGB", rgb.size, background)).convert("L")
    return difference.point(lambda v: 0 if v > 2 else 255)


def faint_words(original, revealed):
    """Words readable in the revealed image that have almost no contrast in the original."""
    grey = ImageOps.grayscale(original.convert("RGB"))
    data = pytesseract.image_to_data(revealed, output_type=pytesseract.Output.DICT)
    words = []
    for word, conf, x, y, w, h in zip(data["text"], data["conf"], data["left"], data["top"],
                                      data["width"], data["height"]):
        if float(conf) < 60 or not re.fullmatch(r"[A-Za-z]{3,}\W?", word.strip()):
            continue
        darkest, lightest = grey.crop((x, y, x + w, y + h)).getextrema()
        if lightest - darkest < MIN_CONTRAST:  # a person can't see it; an AI can
            words.append(word.strip())
    return words


def prescan_image(data):
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception:  # Pillow raises several types for broken files
        return [PrescanFinding("unreadable", "", detail="Not a readable image")]

    findings = []
    for key, text in metadata_texts(image).items():
        findings.append(PrescanFinding("metadata_text", text[:300], detail=f"Hidden in image metadata ({key})"))
        findings += prescan_text(text)

    image = ImageOps.exif_transpose(image)
    revealed = reveal(image)
    try:
        revealed_text = pytesseract.image_to_string(revealed)
        hidden = faint_words(image, revealed)
    except pytesseract.TesseractNotFoundError:
        return findings + [PrescanFinding("ocr_unavailable", "", detail="Tesseract is not installed")]

    if len(hidden) >= 2:  # one stray word can be OCR noise
        findings.append(PrescanFinding("faint_text", " ".join(hidden)[:300],
                                       detail="Text with almost no contrast: a person can't see it, an AI can read it"))
    findings += prescan_text(revealed_text)
    return findings[:MAX_FINDINGS]
