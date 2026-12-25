"""Unicode handling with hard guarantees for Bengali (and other Indic) text.

Rules enforced here (see docs/ARCHITECTURE.md §4):

* Normalise to **NFC** only. NFKC/NFKD would fold characters and is never used,
  because it can change Bengali text.
* Never map glyph codes to characters (i.e. no Bijoy/ANSI "conversion"): if a PDF
  is legacy-encoded we *report* it instead of inventing output.
* Preserve ZWJ (U+200D) and ZWNJ (U+200C) — both carry meaning in Indic scripts.
* Preserve vowel signs, conjuncts (hasant U+09CD), nukta (U+09BC), chandrabindu,
  Bengali digits ০-৯ and the danda punctuation ।/॥.
* The only structural repair is removing a space that splits a consonant from its
  combining mark ("ক া" → "কা"), which OCR often introduces.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

# combining marks that must stay glued to the preceding base letter
BENGALI_MARKS = (
    "\u0981\u0982\u0983"          # chandrabindu, anusvara, visarga
    "\u09bc"                       # nukta
    "\u09be\u09bf\u09c0"           # AA, I, II
    "\u09c1\u09c2\u09c3\u09c4"     # U, UU, vocalic R, vocalic RR
    "\u09c7\u09c8"                 # E, AI
    "\u09cb\u09cc"                 # O, AU
    "\u09cd"                       # hasant / virama
    "\u09d7"                       # AU length mark
    "\u09e2\u09e3"                 # vocalic L, LL
)
DEVANAGARI_MARKS = "\u0900-\u0903\u093a-\u094f\u0951-\u0957\u0962\u0963"
MARK_RANGE = f"[{BENGALI_MARKS}{DEVANAGARI_MARKS}]"

BENGALI_LETTER_RANGE = "\u0980-\u09ff"

# Space inserted between a base letter and a combining mark by sloppy OCR.
_SPLIT_MARK_RE = re.compile(rf"(?<=[{BENGALI_LETTER_RANGE}])([ \t]+)(?={MARK_RANGE})")
# Space before Bengali/Latin punctuation that should hug the previous word.
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([,;:.!?।॥%)\]])(?=\s|$)")
_SPACE_AFTER_OPEN_RE = re.compile(r"([(\[])\s+(?=\S)")
_MULTISPACE_RE = re.compile(r"[ \t\u00a0\u2000-\u200a\u202f\u205f\u3000]{2,}")
_CONTROL_RE = re.compile(r"[\u0000-\u0008\u000b-\u001f\u007f\ufffd]")

ZWJ = "\u200d"
ZWNJ = "\u200c"
PRESERVED_INVISIBLES = {ZWJ, ZWNJ}

# Fonts that indicate a legacy ANSI / Bijoy encoding rather than Unicode.
LEGACY_ANSI_FONTS = {
    "bijoy",
    "boishakhi",
    "sutonnymj",
    "sutonnyomj",
    "sutonnymj2",
    "nikosh",
    "shonar",
    "solaimanlipi ansi",
    "bnkalpurush ansi",
    "ttbijoy",
    "jante",
    "adarshalipi",
    "ansi",
}


class SpanLike(Protocol):
    """Structural type so we can heal spans without importing the layout model."""

    text: str


SpanT = TypeVar("SpanT", bound=SpanLike)


def _replace_text(span: SpanT, text: str) -> SpanT:
    import copy

    clone = copy.copy(span)
    clone.text = text
    return clone


@dataclass(slots=True)
class UnicodeHealth:
    bengali_chars: int = 0
    latin_chars: int = 0
    digits: int = 0
    bengali_ratio: float = 0.0
    latin_ratio: float = 0.0
    suspicious_sequences: int = 0
    legacy_indicators: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "bengali_ratio": round(self.bengali_ratio, 4),
            "latin_ratio": round(self.latin_ratio, 4),
            "suspicious_sequences": self.suspicious_sequences,
            "legacy_indicators": self.legacy_indicators,
        }


def normalize_text(value: str) -> str:
    """NFC only — deliberately not NFKC/NFKD."""
    return unicodedata.normalize("NFC", value)


def clean_inline(value: str) -> str:
    """Clean one line/paragraph without changing any Bengali codepoint."""
    if not value:
        return ""
    text = normalize_text(value)
    text = _CONTROL_RE.sub("", text)
    text = text.replace("\u200b", "").replace("\ufeff", "")  # ZWSP / BOM
    text = text.replace("\u00ad", "")                        # soft hyphen
    text = text.replace("\t", " ")
    # protect meaningful joiners while collapsing ordinary whitespace
    text = _MULTISPACE_RE.sub(" ", text)
    text = _SPLIT_MARK_RE.sub("", text)
    text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    text = _SPACE_AFTER_OPEN_RE.sub(r"\1", text)
    return text.strip()


def join_wrapped_lines(lines: list[str], *, dehyphenate: bool = True) -> str:
    """Join visual lines into one paragraph, repairing hyphenation."""
    merged = ""
    for raw in lines:
        line = clean_inline(raw)
        if not line:
            continue
        if not merged:
            merged = line
            continue
        if dehyphenate and merged.endswith("-") and len(merged) > 2:
            tail, head = merged[-2], line[0]
            # keep real hyphens (e.g. "COVID-19") but heal wrapped words
            if _letterish(tail) and _letterish(head):
                merged = merged[:-1] + line
                continue
        merged = f"{merged} {line}"
    return clean_inline(merged)


def dehyphenate_spans(spans: list[SpanLike]) -> list[SpanLike]:
    """Same hyphen healing as ``join_wrapped_lines`` but run-level.

    A line break inside a word is represented as ``span("-")`` + ``span(" ")`` +
    ``span("rest")``; the space has to disappear together with the hyphen or Word
    would show "conver sion".
    """
    result: list[SpanLike] = []
    index = 0
    while index < len(spans):
        span = spans[index]
        ends_hyphen = span.text.endswith("-") and len(span.text) > 2
        if ends_hyphen and index + 2 < len(spans):
            spacer, following = spans[index + 1], spans[index + 2]
            if not spacer.text.strip() and following.text.strip():
                tail, head = span.text[-2], following.text.lstrip()[0]
                if _letterish(tail) and _letterish(head):
                    span = _replace_text(span, span.text[:-1])
                    result.append(span)
                    index += 2  # skip the whitespace span
                    continue
        result.append(span)
        index += 1
    return result


def _is_bengali(char: str) -> bool:
    return "\u0980" <= char <= "\u09ff"


def _letterish(char: str) -> bool:
    """Letters in either script; Bengali marks count, Bengali digits do not."""
    if not char:
        return False
    if "\u09e6" <= char <= "\u09ef":
        return False
    return char.isalpha() or _is_bengali(char)


def script_health(text: str) -> UnicodeHealth:
    """Script statistics + integrity counters used by the preview API."""
    health = UnicodeHealth()
    if not text:
        return health
    bengali = latin = digits = 0
    for char in text:
        if _is_bengali(char):
            bengali += 1
            if "\u09e6" <= char <= "\u09ef":
                digits += 1
        elif char.isdigit():
            digits += 1
        elif "a" <= char.lower() <= "z" or "\u00c0" <= char <= "\u024f":
            latin += 1
    total = bengali + latin or 1
    health.bengali_chars = bengali
    health.latin_chars = latin
    health.digits = digits
    health.bengali_ratio = bengali / total
    health.latin_ratio = latin / total
    health.suspicious_sequences = count_suspicious_sequences(text)
    health.legacy_indicators = sorted(detect_legacy_ansi_text(text))
    return health


VOWEL_SIGNS = set("\u09be\u09bf\u09c0\u09c1\u09c2\u09c3\u09c4\u09c7\u09c8\u09cb\u09cc\u09d7\u09e2\u09e3")


def count_suspicious_sequences(text: str) -> int:
    """Count combining marks that cannot legally attach (typical OCR damage).

    Legitimate multi-mark clusters are *not* counted: nukta (U+09BC) and hasant
    (U+09CD) may be followed by another mark (ড়ি, ক্ষ), so only a mark that
    starts a syllable or a doubled vowel sign counts as damage.
    """
    problems = 0
    for index, char in enumerate(text):
        if char not in BENGALI_MARKS:
            continue
        previous = text[index - 1] if index else ""
        if not previous or previous.isspace() or previous in ".,।!?;:()[]\"'" or (previous in VOWEL_SIGNS and char in VOWEL_SIGNS):
            problems += 1
    return problems


def detect_legacy_ansi_fonts(font_names: list[str]) -> list[str]:
    """Flag legacy ANSI/Bijoy font families embedded in the PDF."""
    flagged: set[str] = set()
    for name in font_names:
        normalised = name.replace(" ", "").replace("+", "").lower()
        for candidate in LEGACY_ANSI_FONTS:
            needle = candidate.replace(" ", "")
            if needle and needle in normalised:
                flagged.add(name)
                break
    return sorted(flagged)


# Glyphs that Bijoy/ANSI mapping tables place where Bengali letters belong.
BIJOY_ANSI_MARKERS = "\u2020\u2021\u2030\u2039\u203a\u20ac\u2122\u2026\u00a7\u00b0\u00b6"


def detect_legacy_ansi_text(text: str) -> set[str]:
    """Heuristic: dense Latin-1 / punctuation-glyph usage with no Unicode Bengali.

    Legacy ANSI (Bijoy, SutonnyMJ …) PDFs map Bengali letters onto Latin-1 and
    General-Punctuation codepoints, so extracted "text" is full of †, ‡, `, ‡` and
    accented letters while containing no U+0980–U+09FF at all.
    """
    if not text or len(text.strip()) < 40:
        return set()
    suspicious = sum(
        1
        for char in text
        if ("\u00a1" <= char <= "\u00ff") or char in BIJOY_ANSI_MARKERS
    )
    bengali = sum(1 for char in text if _is_bengali(char))
    if bengali == 0 and suspicious / max(1, len(text.strip())) > 0.08:
        return {"text/suspected-ansi-encoding"}
    return set()


def looks_like_bengali(text: str, threshold: float = 0.05) -> bool:
    if not text:
        return False
    bengali = sum(1 for char in text if _is_bengali(char))
    return bengali / max(1, len(text.strip())) >= threshold


def normalize_block(text: str) -> str:
    """Final normalisation applied right before writing to DOCX."""
    return clean_inline(normalize_text(text))
