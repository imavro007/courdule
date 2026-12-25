"""Unicode guarantees for Bengali text (the highest-risk area of the project)."""

from __future__ import annotations

import unicodedata

import pytest
from app.pipeline.unicode_utils import (
    clean_inline,
    count_suspicious_sequences,
    dehyphenate_spans,
    detect_legacy_ansi_fonts,
    detect_legacy_ansi_text,
    join_wrapped_lines,
    normalize_text,
    script_health,
)


def test_nfc_is_used_and_codepoints_are_preserved():
    # "ি" (U+09BF) + "ক" decomposed input must normalise without losing marks
    text = "ক\u09bf" + "ষ"
    normalised = normalize_text(text)
    assert unicodedata.is_normalized("NFC", normalised)
    assert normalised == text


def test_normalisation_is_canonical_never_compatibility_folding():
    # NFC is allowed to expose the canonical nukta form (U+09DC -> U+09A1 U+09BC),
    # but nothing may be lost: the result must stay canonically equivalent.
    text = "\u09dc"  # ড়
    result = normalize_text(text)
    assert unicodedata.normalize("NFD", result) == unicodedata.normalize("NFD", text)
    # a compatibility-only character (Bengali rupee mark has no compat mapping, use
    # the fullwidth solidus which NFKC would fold) must be untouched
    assert normalize_text("\uff0f") == "\uff0f"


def test_zwj_and_zwnj_are_preserved():
    assert clean_inline("ক\u09cd\u200dষ") == "ক\u09cd\u200dষ"
    assert clean_inline("র\u09cd\u200cশ") == "র\u09cd\u200cশ"


def test_space_splitting_a_consonant_cluster_is_repaired():
    assert clean_inline("ক া") == "কা"
    assert clean_inline("বাংলা ে") == "বাংলাে"


def test_vowel_signs_conjuncts_and_digits_survive():
    sample = "ক্ষ্মী ১০২ টি সংখ্যা ড়ঢ়য়ঁ"
    cleaned = clean_inline(sample)
    assert unicodedata.normalize("NFD", cleaned) == unicodedata.normalize("NFD", sample)
    # nothing removed, nothing substituted
    assert len(cleaned) == len(unicodedata.normalize("NFC", sample))
    for char in "ক্ষ্মী১০২সংখ্যা":
        assert char in cleaned


def test_control_characters_and_soft_hyphens_removed():
    assert clean_inline("নথি\u00adপত্র\u0000") == "নথিপত্র"


def test_whitespace_collapsed_and_punctuation_hugged():
    assert clean_inline("শব্দ    শব্দ , পরের") == "শব্দ শব্দ, পরের"


def test_dehyphenation_joins_wrapped_words():
    assert join_wrapped_lines(["conver-", "sion works"]) == "conversion works"
    assert join_wrapped_lines(["বাংলা-", "নথি"]) == "বাংলানথি"
    # real hyphens survive when the next word starts a new term
    assert join_wrapped_lines(["COVID-19", "update"]) == "COVID-19 update"


def test_script_health_counts_bengali_and_latin():
    health = script_health("বাংলা Unicode test ১২৩")
    assert health.bengali_chars > 0
    assert health.latin_chars > 0
    assert health.digits >= 3
    assert 0 < health.bengali_ratio < 1
    assert health.suspicious_sequences == 0


def test_suspicious_sequence_detection_is_not_over_eager():
    # legitimate clusters: nukta + vowel sign, hasant + consonant
    assert count_suspicious_sequences("হয়েছে ক্ষমতা") == 0
    # genuinely broken: mark at start, mark after space, doubled vowel sign
    assert count_suspicious_sequences("ি শুরু") > 0
    assert count_suspicious_sequences("কিি") > 0


def test_legacy_ansi_fonts_are_flagged_not_converted():
    flagged = detect_legacy_ansi_fonts(["SutonnyMJ", "Vrinda", "NotoSansBengali-Regular"])
    assert "SutonnyMJ" in flagged
    assert "NotoSansBengali-Regular" not in flagged


def test_legacy_ansi_text_heuristic():
    latin_garbage = "Avgvi †`k evsjv‡`k " * 3
    assert detect_legacy_ansi_text(latin_garbage)
    assert not detect_legacy_ansi_text("আমাদের দেশ বাংলাদেশ " * 3)


@pytest.mark.parametrize("text", ["", "   ", "\n\n"])
def test_empty_inputs_are_safe(text: str):
    assert clean_inline(text) == ""
    assert join_wrapped_lines([text]) == ""
    assert script_health(text).bengali_chars == 0


def test_dehyphenate_spans_drops_the_join_space():
    from app.pipeline.model import Span

    healed = dehyphenate_spans([Span("conver-", bold=False), Span(" "), Span("sion works")])
    assert [span.text for span in healed] == ["conver", "sion works"]
    # a real hyphen ("COVID-19") keeps its space
    kept = dehyphenate_spans([Span("COVID-"), Span(" "), Span("19 update")])
    assert [span.text for span in kept] == ["COVID-", " ", "19 update"]
