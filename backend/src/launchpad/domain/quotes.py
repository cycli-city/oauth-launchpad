"""Finds a quoted passage in a document, tolerating formatting but not paraphrase."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from .evidence import QuoteMatch

MIN_QUOTE_CHARS = 12
MAX_QUOTE_CHARS = 900
# A repaired quote is replaced by the document's own words before anyone judges it, so a small slip
# in copying is harmless. Below this it is a paraphrase.
_REPAIR_THRESHOLD = 0.9

_CHAR_MAP = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2011": "-",
        "\u00a0": " ",
        "\u200b": "",
        "\ufeff": "",
    }
)
# Markdown and extraction artefacts that carry no meaning for a quote comparison.
_MARKUP = re.compile(r"[`*_#>|\\]+")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


@dataclass(frozen=True)
class QuoteResult:
    match: QuoteMatch
    # The document's own text for the passage; what we store and show.
    text: str
    score: float


def _fold(char: str) -> str:
    return unicodedata.normalize("NFKC", char.translate(_CHAR_MAP)).lower()


def _normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Normalised text plus, for each of its characters, the index it came from."""
    out: list[str] = []
    index: list[int] = []
    pos = 0
    pending_space = False
    skip = {i for m in _LINK.finditer(text) for i in range(m.end(1), m.end())}
    skip |= {m.start() for m in _LINK.finditer(text)}
    while pos < len(text):
        char = text[pos]
        if pos in skip or _MARKUP.match(char):
            pos += 1
            continue
        folded = _fold(char)
        for piece in folded:
            if piece.isspace():
                pending_space = bool(out)
                continue
            if pending_space:
                out.append(" ")
                index.append(pos)
                pending_space = False
            out.append(piece)
            index.append(pos)
        pos += 1
    return "".join(out), index


def normalize(text: str) -> str:
    return _normalize_with_map(text)[0]


def _slice(document: str, index: list[int], start: int, end: int) -> str:
    raw = document[index[start] : index[end - 1] + 1]
    return re.sub(r"\s+", " ", raw).strip()


def locate(quote: str, document: str) -> QuoteResult:
    """Find `quote` in `document`: exact, then normalised, then a near-exact repair.

    A repair only succeeds above a high similarity bar and never when the numbers differ, because
    a wrong digit in "up to 100 users" is precisely the error this exists to catch.
    """
    quote = quote.strip().strip('"\u201c\u201d').strip()
    if quote and quote in document:
        return QuoteResult(QuoteMatch.EXACT, re.sub(r"\s+", " ", quote), 1.0)

    doc_norm, index = _normalize_with_map(document)
    needle = normalize(quote)
    if len(needle) < MIN_QUOTE_CHARS or not doc_norm:
        return QuoteResult(QuoteMatch.NOT_FOUND, quote, 0.0)

    at = doc_norm.find(needle)
    if at >= 0:
        return QuoteResult(
            QuoteMatch.NORMALIZED, _slice(document, index, at, at + len(needle)), 1.0
        )

    best = _best_window(needle, doc_norm)
    if best is not None:
        start, end, score = best
        found = _slice(document, index, start, end)
        if score >= _REPAIR_THRESHOLD and numbers_in(quote) == numbers_in(found):
            return QuoteResult(QuoteMatch.REPAIRED, found, score)
        return QuoteResult(QuoteMatch.NOT_FOUND, found, score)
    return QuoteResult(QuoteMatch.NOT_FOUND, quote, 0.0)


def _best_window(needle: str, haystack: str) -> tuple[int, int, float] | None:
    """Closest same-length window, seeded by the needle's rarest words so it stays cheap."""
    words = sorted({w for w in needle.split() if len(w) > 4}, key=len, reverse=True)[:6]
    starts: set[int] = set()
    for word in words:
        offset = needle.find(word)
        pos = haystack.find(word)
        hits = 0
        while pos >= 0 and hits < 40:
            starts.add(max(0, pos - offset))
            pos = haystack.find(word, pos + 1)
            hits += 1
    best: tuple[int, int, float] | None = None
    for start in starts:
        end = min(len(haystack), start + len(needle))
        if end - start < MIN_QUOTE_CHARS:
            continue
        matcher = SequenceMatcher(None, needle, haystack[start:end], autojunk=False)
        if best is not None and matcher.quick_ratio() <= best[2]:
            continue
        score = matcher.ratio()
        if best is None or score > best[2]:
            best = (start, end, score)
    if best is None:
        return None
    start, end, score = best
    # Snap to word boundaries so the stored quote does not start mid-word.
    while start > 0 and haystack[start - 1] != " ":
        start -= 1
    while end < len(haystack) and haystack[end - 1] != " " and haystack[end] != " ":
        end += 1
    return start, end, score


_WORD_NUMBERS = {
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "twelve": "12",
}
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def numbers_in(text: str) -> set[str]:
    found = {n.replace(",", "") for n in _NUMBER.findall(text)}
    found |= {_WORD_NUMBERS[w] for w in re.findall(r"[a-z]+", text.lower()) if w in _WORD_NUMBERS}
    return found


_UNIT = (
    r"(?:minutes?|mins?|hours?|hrs?|(?:business |working |calendar )?days?|weeks?|months?|years?)"
)
_NUM = r"(?:\d+(?:\.\d+)?|" + "|".join(_WORD_NUMBERS) + r")"
_DURATION = re.compile(
    # The optional bracket reads the legal style, "ten (10) days".
    rf"\b({_NUM})\)?(?:\s*(?:-|\u2013|\u2014|to|or|and)\s*({_NUM}))?[\s-]*({_UNIT})\b",
    re.IGNORECASE,
)
_UNIT_ROOT = {"min": "minute", "hr": "hour"}


_DAYS = {"minute": 1 / 1440, "hour": 1 / 24, "day": 1.0, "week": 7.0, "month": 30.0, "year": 365.0}


def days_stated(text: str) -> set[float]:
    """Every duration in days. Business days also count as the calendar days they span."""
    found = {round(float(n) * _DAYS[unit], 3) for n, unit in durations_in(text)}
    for low, high, unit in _DURATION.findall(text):
        if unit.lower().startswith(("business", "working")):
            numbers = [float(_WORD_NUMBERS.get(n.lower(), n)) for n in (low, high) if n]
            found |= {round(n * 7 / 5, 3) for n in numbers}
    return found


def durations_in(text: str) -> set[tuple[str, str]]:
    """Every (number, unit) stated, so "2-4 weeks" gives {(2, week), (4, week)}."""
    found: set[tuple[str, str]] = set()
    for low, high, unit in _DURATION.findall(text):
        root = unit.lower().split()[-1].rstrip("s")
        root = _UNIT_ROOT.get(root, root)
        for number in (low, high):
            if number:
                found.add((_WORD_NUMBERS.get(number.lower(), number), root))
    return found
