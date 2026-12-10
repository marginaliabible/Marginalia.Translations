#!/usr/bin/env python3
"""Import Literal Translations According to Usage PDF into Marginalia translation JSON.

Usage (from repo root or anywhere):
  python src/TWI/import_literals.py
  python src/TWI/import_literals.py --pdf PATH --out PATH
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

import pdfplumber

SCRIPT_DIR = Path(__file__).resolve().parent
TRANSLATIONS_ROOT = SCRIPT_DIR.parents[1]
SOURCE_ROOT = TRANSLATIONS_ROOT.parent
DEFAULT_PDF = (
    SOURCE_ROOT
    / "Marginalia.MarkupServer"
    / "work"
    / "documents"
    / "Literal Translations According to Usage.pdf"
)
DEFAULT_OUT = TRANSLATIONS_ROOT / "license-pending" / "TWI" / "literals.json"

TRANSLATION_LABEL = "Literal Translation According to Usage"

BOOK_HEADERS = {
    "GENESIS": "Genesis",
    "EXODUS": "Exodus",
    "LEVITICUS": "Leviticus",
    "NUMBERS": "Numbers",
    "DEUTERONOMY": "Deuteronomy",
    "JOSHUA": "Joshua",
    "JUDGES": "Judges",
    "RUTH": "Ruth",
    "I SAMUEL": "1 Samuel",
    "II SAMUEL": "2 Samuel",
    "I KINGS": "1 Kings",
    "II KINGS": "2 Kings",
    "I CHRONICLES": "1 Chronicles",
    "II CHRONICLES": "2 Chronicles",
    "EZRA": "Ezra",
    "NEHEMIAH": "Nehemiah",
    "ESTHER": "Esther",
    "JOB": "Job",
    "PSALMS": "Psalms",
    "PSALM": "Psalms",
    "PROVERBS": "Proverbs",
    "ECCLESIASTES": "Ecclesiastes",
    "SONG OF SOLOMON": "Song of Solomon",
    "ISAIAH": "Isaiah",
    "JEREMIAH": "Jeremiah",
    "LAMENTATIONS": "Lamentations",
    "EZEKIEL": "Ezekiel",
    "DANIEL": "Daniel",
    "HOSEA": "Hosea",
    "JOEL": "Joel",
    "AMOS": "Amos",
    "OBADIAH": "Obadiah",
    "JONAH": "Jonah",
    "MICAH": "Micah",
    "NAHUM": "Nahum",
    "HABAKKUK": "Habakkuk",
    "ZEPHANIAH": "Zephaniah",
    "HAGGAI": "Haggai",
    "ZECHARIAH": "Zechariah",
    "MALACHI": "Malachi",
    "MATTHEW": "Matthew",
    "MARK": "Mark",
    "LUKE": "Luke",
    "JOHN": "John",
    "ACTS": "Acts",
    "ROMANS": "Romans",
    "I CORINTHIANS": "1 Corinthians",
    "II CORINTHIANS": "2 Corinthians",
    "GALATIANS": "Galatians",
    "EPHESIANS": "Ephesians",
    "PHILIPPIANS": "Philippians",
    "COLOSSIANS": "Colossians",
    "I THESSALONIANS": "1 Thessalonians",
    "II THESSALONIANS": "2 Thessalonians",
    "I TIMOTHY": "1 Timothy",
    "II TIMOTHY": "2 Timothy",
    "TITUS": "Titus",
    "PHILEMON": "Philemon",
    "HEBREWS": "Hebrews",
    "JAMES": "James",
    "I PETER": "1 Peter",
    "II PETER": "2 Peter",
    "I JOHN": "1 John",
    "II JOHN": "2 John",
    "III JOHN": "3 John",
    "JUDE": "Jude",
    "REVELATION": "Revelation",
}

BOOK_PREFIX_RE = re.compile(
    r"^(?P<book>"
    r"Genesis|Exodus|Leviticus|Numbers|Deuteronomy|Joshua|Judges|Ruth|"
    r"(?:I|II|III|1|2|3)\s+(?:Samuel|Kings|Chronicles|Corinthians|Thessalonians|Timothy|Peter|John)|"
    r"Ezra|Nehemiah|Esther|Job|Psalms?|Proverbs|Ecclesiastes|Song(?: of Solomon)?|"
    r"Isaiah|Jeremiah|Lamentations|Ezekiel|Daniel|Hosea|Joel|Amos|Obadiah|Jonah|"
    r"Micah|Nahum|Habakkuk|Zephaniah|Haggai|Zechariah|Malachi|"
    r"Matthew|Mark|Luke|John|Acts|Romans|Galatians|Ephesians|Philippians|Colossians|"
    r"Titus|Philemon|Hebrews|James|Jude|Revelation"
    r")\b",
    re.IGNORECASE,
)

REF_START_RE = re.compile(
    r"^(?:"
    r"(?P<book>"
    r"Genesis|Exodus|Leviticus|Numbers|Deuteronomy|Joshua|Judges|Ruth|"
    r"(?:I|II|III|1|2|3)\s+(?:Samuel|Kings|Chronicles|Corinthians|Thessalonians|Timothy|Peter|John)|"
    r"Ezra|Nehemiah|Esther|Job|Psalms?|Proverbs|Ecclesiastes|Song(?: of Solomon)?|"
    r"Isaiah|Jeremiah|Lamentations|Ezekiel|Daniel|Hosea|Joel|Amos|Obadiah|Jonah|"
    r"Micah|Nahum|Habakkuk|Zephaniah|Haggai|Zechariah|Malachi|"
    r"Matthew|Mark|Luke|John|Acts|Romans|Galatians|Ephesians|Philippians|Colossians|"
    r"Titus|Philemon|Hebrews|James|Jude|Revelation"
    r")\s+)?"
    r"(?P<chapter>\d+)\s*:\s*(?P<verse>\d+)\b",
    re.IGNORECASE,
)

BARE_VERSE_RE = re.compile(r"^(?P<verse>\d+)\b(?!\s*:)")
SOURCE_ONLY_RE = re.compile(r"^\([^)]*(?:\)\s*)?$")
PAGE_RE = re.compile(r"^Page(?:\s+\d+)?$", re.IGNORECASE)
HEADER_RE = re.compile(r"^Literal Translations according to Usage", re.IGNORECASE)
FOOTNOTE_BODY_RE = re.compile(r"^\d+\.\s")
INTRO_RE = re.compile(
    r"^All literal translations according to usage",
    re.IGNORECASE,
)
# Only true secondary renderings — never the first/only source for a verse.
ALT_SOURCE_RE = re.compile(
    r"^\((?:alternate(?!\s+expanded)|more simply|expanded translation(?!, from)|in essence)\b",
    re.IGNORECASE,
)
ALT_EXPANDED_MARKER_RE = re.compile(
    r"^\(alternate expanded translation\)\s*$",
    re.IGNORECASE,
)
NO_EXPANDED_RE = re.compile(r"^\[No expanded translation\]\s*$", re.IGNORECASE)

# Bibliographic / meta notes after a ref — NOT prose that happens to start with "(".
META_SOURCE_START_RE = re.compile(
    r"^\((?:"
    r"alternate|more simply|in essence|expanded(?:\s+literal)?\s+translation|"
    r"a more (?:accurate|literal)|a literal\b|"
    r"the (?:verse|text|correct|“original”|\"original\")|"
    r"correct translation|literal translation|literal and accurate|"
    r"extensive literal|with accurate punctuation|in other words|"
    r"literal according|literal from|the correct reading|"
    r"accurate and more emphatic|translation according to"
    r")",
    re.IGNORECASE,
)
BIB_SOURCE_RE = re.compile(
    r"\b(?:p\.|pp\.|STS\b|The Way Magazine|Way Corps|University of Life|"
    r"Receiving the Holy Spirit Today|Jesus Christ Our|Jesus Christ Is Not God|"
    r"Order My Steps|Power for Abundant|Are the Dead Alive|The Word’s Way|"
    r"The Word's Way|God’s Magnified Word|God's Magnified Word|"
    r"The New, Dynamic Church|The Bible Tells Me So|The Living Word Speaks|"
    r"Bible Kinds of Faith|Demonstrating God’s Power|Demonstrating God's Power)\b",
    re.IGNORECASE,
)

EXPANDED_X0 = 155.0
PRIMARY_CONT_X0 = 150.0
FOOTNOTE_SIZE = 9.5


def normalize_book_name(raw: str) -> str:
    key = re.sub(r"\s+", " ", raw.strip().upper())
    key = key.replace("PSALM", "PSALMS") if key == "PSALM" else key
    if key in BOOK_HEADERS:
        return BOOK_HEADERS[key]
    # Arabic / mixed forms
    key2 = (
        key.replace("I ", "1 ")
        .replace("II ", "2 ")
        .replace("III ", "3 ")
    )
    # Title-case fallback after numeral normalization
    parts = key2.lower().split()
    titled = " ".join(p.upper() if p.isdigit() else p.capitalize() for p in parts)
    if titled == "Psalms" or titled == "Psalm":
        return "Psalms"
    # Map through BOOK_HEADERS via constructed uppercase roman forms
    roman = (
        titled.replace("1 ", "I ")
        .replace("2 ", "II ")
        .replace("3 ", "III ")
        .upper()
    )
    if roman in BOOK_HEADERS:
        return BOOK_HEADERS[roman]
    if titled.upper() in BOOK_HEADERS:
        return BOOK_HEADERS[titled.upper()]
    return titled


def clean_text(text: str) -> str:
    text = text.replace("\u00ad", "")  # soft hyphen
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    # Drop orphaned page-footer word if a digit was filtered elsewhere
    text = re.sub(r"\s+Page$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip()


def extract_page_lines(page) -> list[dict]:
    """Rebuild lines from chars, dropping footnote-sized glyphs."""
    buckets: dict[int, list] = defaultdict(list)
    for c in page.chars:
        if not c.get("text"):
            continue
        size = float(c.get("size") or 0)
        if size and size < FOOTNOTE_SIZE:
            continue
        top = round(float(c["top"]) / 2.0) * 2
        buckets[top].append(c)

    lines = []
    for top in sorted(buckets):
        chars = sorted(buckets[top], key=lambda c: c["x0"])
        if not chars:
            continue
        text = "".join(c["text"] for c in chars)
        # Collapse weird spacing from PDF extraction while preserving leading indent signal via x0
        text = re.sub(r"[ \t]+", " ", text).strip()
        if not text:
            continue
        x0 = float(chars[0]["x0"])
        italic = any(
            "Italic" in str(c.get("fontname") or "") for c in chars
        )
        lines.append({"top": top, "x0": x0, "text": text, "italic": italic})
    return lines


def is_book_header(text: str) -> str | None:
    t = text.strip()
    if HEADER_RE.match(t) or PAGE_RE.match(t) or INTRO_RE.match(t):
        return None
    # Exact ALL-CAPS book header
    key = re.sub(r"\s+", " ", t.upper())
    if key in BOOK_HEADERS:
        return BOOK_HEADERS[key]
    # Header glued to running title: handled elsewhere
    return None


def strip_running_header(text: str) -> str:
    return HEADER_RE.sub("", text).strip()


def parse_ref_and_rest(text: str, current_book: str | None) -> tuple | None:
    """
    Return (book, chapter, verse, rest_text, is_source_line_start) or None.
    """
    t = text.strip()
    m = REF_START_RE.match(t)
    if m:
        book_raw = m.group("book")
        book = normalize_book_name(book_raw) if book_raw else current_book
        chapter = int(m.group("chapter"))
        verse = int(m.group("verse"))
        rest = t[m.end() :].strip()
        return book, chapter, verse, rest, rest.startswith("(")

    # Single-chapter books often use bare verse numbers: "3 (source)" / "1 Paul,..."
    single_chapter_books = {
        "Obadiah",
        "Philemon",
        "2 John",
        "3 John",
        "Jude",
    }
    if current_book in single_chapter_books:
        m2 = BARE_VERSE_RE.match(t)
        if m2:
            verse = int(m2.group("verse"))
            rest = t[m2.end() :].strip()
            return current_book, 1, verse, rest, rest.startswith("(")
    return None


def rest_is_source_note(rest: str) -> bool:
    """True for `(The Way Magazine, p. 8)`; false for `(since, when we shall be clothed…)`."""
    if not rest.startswith("("):
        return False
    if ALT_SOURCE_RE.match(rest) or META_SOURCE_START_RE.match(rest):
        return True
    if BIB_SOURCE_RE.search(rest):
        return True
    # Multi-line citation opener: "(…, from The Word's Way" — not prose like "free from bonds"
    if ")" not in rest and (
        re.search(r"\b(?:p\.|pp\.|STS|according to usage)\b", rest, re.IGNORECASE)
        or re.search(r",\s*from\b|\bfrom\s+The\b|\bfrom\s*$", rest, re.IGNORECASE)
    ):
        return True
    return False


def looks_like_range_heading(text: str) -> bool:
    """Psalm 19:1-4 (source) / John 21:18 and 19 (source) — verse bodies follow on later lines."""
    t = text.strip()
    # Must look like a ref heading and include an actual range marker.
    if not (BOOK_PREFIX_RE.match(t) or re.match(r"^\d+\s*:\s*\d+", t)):
        return False
    # "12:8-10", "4:25-5:1", "10:10 and 11", "21:18 and 19", "13:1,2,5"
    if re.search(r"\d+\s*:\s*\d+\s*[-–]\s*\d+", t):
        return True
    if re.search(r"\d+\s*:\s*\d+\s+and\s+\d+", t, re.I):
        return True
    if re.search(r"\d+\s*:\s*\d+(?:\s*,\s*\d+)+", t):
        return True
    return False


def should_skip_line(text: str) -> bool:
    t = text.strip()
    if not t:
        return True
    if PAGE_RE.match(t):
        return True
    if HEADER_RE.match(t) and len(t) < 80:
        return True
    if FOOTNOTE_BODY_RE.match(t):
        return True
    if INTRO_RE.match(t):
        return True
    if t.startswith("courses, Parts") or t.startswith("Translations according to Usage:"):
        return True
    if t.startswith("packet Literal") or t.startswith("according to Usage: The Church"):
        return True
    if "published in 1986" in t and "Way Corps" in t:
        return True
    if NO_EXPANDED_RE.match(t):
        return True
    if t.upper() in {"THANKSGIVING."}:
        return True
    if "AND WORTH RECEIVING IN TOTALITY" in t.upper():
        return True
    if t.startswith("but was not included in the Literal Translations"):
        return True
    return False


def finalize_verse(
    literal_buf: list[str],
    expanded_buf: list[str],
    alt_expanded_buf: list[str],
) -> str:
    literal = clean_text(" ".join(literal_buf))
    if not literal:
        return ""
    parts = [literal]
    expanded = clean_text(" ".join(expanded_buf))
    if expanded:
        parts.append(f"*Expanded:* {expanded}")
    alt = clean_text(" ".join(alt_expanded_buf))
    if alt:
        parts.append(f"*Alt. Expanded:* {alt}")
    return "\r\n".join(parts)


def import_pdf(pdf_path: Path) -> dict:
    verses: dict[tuple[str, int, int], str] = {}
    order: list[tuple[str, int, int]] = []
    current_book: str | None = None
    collecting_key: tuple[str, int, int] | None = None
    literal_buf: list[str] = []
    expanded_buf: list[str] = []
    alt_expanded_buf: list[str] = []
    in_alt_expanded = False
    skip_current = False  # alternate source for already-seen verse
    awaiting_source_close = False

    def reset_buffers():
        nonlocal collecting_key, literal_buf, expanded_buf, alt_expanded_buf
        nonlocal in_alt_expanded, skip_current, awaiting_source_close
        collecting_key = None
        literal_buf = []
        expanded_buf = []
        alt_expanded_buf = []
        in_alt_expanded = False
        skip_current = False
        awaiting_source_close = False

    def commit():
        nonlocal collecting_key, literal_buf, expanded_buf, alt_expanded_buf
        nonlocal in_alt_expanded, skip_current, awaiting_source_close
        if collecting_key and literal_buf and not skip_current:
            text = finalize_verse(literal_buf, expanded_buf, alt_expanded_buf)
            if text and collecting_key not in verses:
                verses[collecting_key] = text
                order.append(collecting_key)
        reset_buffers()

    def start_verse(key: tuple[str, int, int], skip: bool):
        nonlocal collecting_key, skip_current, awaiting_source_close, in_alt_expanded
        nonlocal literal_buf, expanded_buf, alt_expanded_buf
        collecting_key = key
        skip_current = skip
        awaiting_source_close = False
        in_alt_expanded = False
        literal_buf = []
        expanded_buf = []
        alt_expanded_buf = []

    def append_body(text: str, x0: float, _italic: bool = False) -> None:
        nonlocal in_alt_expanded
        if NO_EXPANDED_RE.match(text):
            return
        if ALT_EXPANDED_MARKER_RE.match(text):
            in_alt_expanded = True
            return
        if in_alt_expanded:
            # Alt-expanded wraps may sit at left margin or indent; keep collecting until next ref
            alt_expanded_buf.append(text)
            return
        # Indented column = expanded translation (x0 ~162)
        if x0 >= EXPANDED_X0:
            expanded_buf.append(text)
            return
        # Primary/literal column (x0 ~72–144)
        literal_buf.append(text)

    with pdfplumber.open(pdf_path) as pdf:
        for page_index, page in enumerate(pdf.pages):
            if page_index < 3:  # start at page 4
                continue
            lines = extract_page_lines(page)
            in_footnote = False
            for line in lines:
                text = strip_running_header(line["text"]).strip()
                x0 = line["x0"]
                italic = bool(line.get("italic"))

                if not text:
                    continue

                # Bottom-of-page footnotes: "1. In this teaching..." plus wrapped continuations
                if FOOTNOTE_BODY_RE.match(text):
                    in_footnote = True
                    continue
                if in_footnote:
                    # Stay in footnote until a new book/ref heading; ignore wrapped note text
                    if is_book_header(text) or parse_ref_and_rest(text, current_book):
                        in_footnote = False
                    else:
                        continue

                # Alt-expanded marker must win before generic source-note handling
                if ALT_EXPANDED_MARKER_RE.match(text):
                    if collecting_key is not None and not skip_current:
                        in_alt_expanded = True
                    continue

                # Expanded column while collecting a verse
                if (
                    collecting_key is not None
                    and not skip_current
                    and not awaiting_source_close
                    and x0 >= EXPANDED_X0
                    and x0 < 200
                    and not rest_is_source_note(text)
                ):
                    append_body(text, x0, italic)
                    continue

                # High-x source continuation like "May/June 1995, p. 15)"
                if awaiting_source_close and x0 >= EXPANDED_X0:
                    if ")" in text:
                        awaiting_source_close = False
                        after = text[text.find(")") + 1 :].strip()
                        if after and collecting_key and not skip_current:
                            append_body(after, 72.0, italic)
                    continue

                if should_skip_line(text):
                    book = is_book_header(text)
                    if book:
                        commit()
                        current_book = book
                    continue

                book = is_book_header(text)
                if book:
                    commit()
                    current_book = book
                    continue

                # Source-only continuation / alternate source lines (not prose parentheses)
                if rest_is_source_note(text) or (
                    awaiting_source_close and ")" in text and not literal_buf
                ):
                    if awaiting_source_close and not rest_is_source_note(text):
                        if ")" in text:
                            awaiting_source_close = False
                            after = text[text.find(")") + 1 :].strip()
                            if after and collecting_key and not skip_current:
                                append_body(after, x0, italic)
                        continue

                    # New parenthetical while collecting — alternate/more simply
                    if collecting_key is not None:
                        commit()
                    # "(more simply..." without a new ref applies to the previous verse — skip body
                    if ALT_SOURCE_RE.match(text) or text.lower().startswith("(expanded"):
                        reset_buffers()
                        skip_current = True
                        awaiting_source_close = ")" not in text
                        continue
                    continue

                parsed = parse_ref_and_rest(text, current_book)
                if parsed:
                    book, chapter, verse, rest, _is_source_flag = parsed
                    if not book:
                        continue
                    current_book = book

                    # Range headings like "Psalm 19:1-4 (STS...)" — don't treat as verse 1 body
                    if looks_like_range_heading(text):
                        commit()
                        current_book = book
                        awaiting_source_close = "(" in text and ")" not in text
                        continue

                    # "Romans 4:25 (source)" single-verse heading with body on following lines
                    if rest_is_source_note(rest):
                        commit()
                        key = (book, chapter, verse)
                        skip = key in verses or bool(ALT_SOURCE_RE.match(rest))
                        start_verse(key, skip)
                        if ")" in rest:
                            awaiting_source_close = False
                            after = rest[rest.find(")") + 1 :].strip()
                            if after and not skip_current:
                                append_body(after, x0, italic)
                        else:
                            awaiting_source_close = True
                        continue

                    # Continuous form: "5:12 As by one man..." / "5:3 (since, when..."
                    commit()
                    key = (book, chapter, verse)
                    start_verse(key, key in verses)
                    if rest and not skip_current:
                        append_body(rest, x0, italic)
                    continue

                # Continuation of current verse body
                if collecting_key is not None and not skip_current:
                    if awaiting_source_close:
                        if ")" in text:
                            awaiting_source_close = False
                            after = text[text.find(")") + 1 :].strip()
                            if after:
                                append_body(after, x0, italic)
                        continue
                    append_body(text, x0, italic)
                elif skip_current and collecting_key is None:
                    # Consuming alternate body until next ref — ignore
                    continue

            # don't commit across pages — verses can span pages

    commit()

    # Build nested structure preserving first-seen book order
    books_map: dict[str, dict[int, dict[int, str]]] = {}
    book_order: list[str] = []
    for book, chapter, verse in order:
        if book not in books_map:
            books_map[book] = {}
            book_order.append(book)
        books_map[book].setdefault(chapter, {})[verse] = verses[(book, chapter, verse)]

    books_out = []
    for book in book_order:
        chapters_out = []
        for chapter in sorted(books_map[book]):
            verses_out = [
                {"verse": v, "text": books_map[book][chapter][v]}
                for v in sorted(books_map[book][chapter])
            ]
            chapters_out.append({"chapter": chapter, "verses": verses_out})
        books_out.append({"name": book, "chapters": chapters_out})

    return {
        "translation": TRANSLATION_LABEL,
        "books": books_out,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Import Literal Translations According to Usage into literals.json"
    )
    parser.add_argument(
        "--pdf",
        type=Path,
        default=DEFAULT_PDF,
        help=f"Source PDF (default: {DEFAULT_PDF})",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"Output JSON (default: {DEFAULT_OUT})",
    )
    args = parser.parse_args(argv)

    pdf_path = args.pdf.resolve()
    out_path = args.out.resolve()
    if not pdf_path.is_file():
        raise SystemExit(f"PDF not found: {pdf_path}")

    data = import_pdf(pdf_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verse_count = sum(
        len(ch["verses"]) for b in data["books"] for ch in b["chapters"]
    )
    print(f"Wrote {out_path}")
    print(f"Books: {len(data['books'])}, verses: {verse_count}")
    for b in data["books"]:
        n = sum(len(ch["verses"]) for ch in b["chapters"])
        print(f"  {b['name']}: {n} verses, chapters { [c['chapter'] for c in b['chapters']] }")


if __name__ == "__main__":
    main()
