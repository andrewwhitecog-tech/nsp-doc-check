"""Plain-language readability scoring (Flesch Reading Ease, Flesch-Kincaid Grade, long sentences)."""
from __future__ import annotations

import re
from typing import Any

_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_SENTENCE_SPLIT_RE = re.compile(r"[.!?]+(?:\s+|$)|\n{2,}")
_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+", re.I)
_MD_CODE_BLOCK_RE = re.compile(r"```.*?```", re.S)
_MD_INLINE_CODE_RE = re.compile(r"`[^`]+`")
_MD_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]+\)")
_MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.M)
_MD_DECOR_RE = re.compile(r"[*_~>#|]+")


def count_syllables(word: str) -> int:
    """Estimate English syllable count cleanly using vowel-cluster heuristic."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    if w.endswith("es") or w.endswith("ed"):
        if not (w.endswith("ted") or w.endswith("ded") or w.endswith("ses") or w.endswith("zes") or w.endswith("ches") or w.endswith("shes")):
            w = w[:-2]
    elif w.endswith("e") and not w.endswith("le"):
        w = w[:-1]
    groups = _VOWEL_GROUP_RE.findall(w)
    return max(1, len(groups))


def strip_markdown_to_prose(text: str) -> str:
    """Remove Markdown code fences, URLs, and formatting markers while keeping readable text."""
    s = _MD_CODE_BLOCK_RE.sub("\n", text)
    s = _MD_INLINE_CODE_RE.sub("code", s)
    s = _MD_LINK_RE.sub(r"\1", s)
    s = _MD_HEADING_RE.sub("", s)
    s = _MD_DECOR_RE.sub(" ", s)
    return s


def analyze_readability(text: str, *, max_sentence_words: int = 28) -> dict[str, Any]:
    """Compute Flesch Reading Ease, Flesch-Kincaid Grade Level, and long-sentence warnings."""
    raw_sentences = [seg.strip() for seg in _SENTENCE_SPLIT_RE.split(text) if seg.strip()]
    sentences: list[tuple[str, list[str]]] = []
    all_words: list[str] = []

    for seg in raw_sentences:
        words = _WORD_RE.findall(seg)
        if words:
            sentences.append((seg, words))
            all_words.extend(words)

    word_count = len(all_words)
    sentence_count = len(sentences)
    if word_count == 0 or sentence_count == 0:
        return {
            "words": 0,
            "sentences": 0,
            "syllables": 0,
            "avg_sentence_words": 0.0,
            "flesch_reading_ease": 100.0,
            "fk_grade": 0.0,
            "complex_word_pct": 0.0,
            "long_sentences": [],
        }

    syllables = sum(count_syllables(w) for w in all_words)
    complex_words = sum(1 for w in all_words if count_syllables(w) >= 3)
    wps = word_count / sentence_count
    spw = syllables / word_count

    fre = 206.835 - (1.015 * wps) - (84.6 * spw)
    fk_grade = (0.39 * wps) + (11.8 * spw) - 15.59

    long_sentences = [
        {"word_count": len(ws), "excerpt": " ".join(ws[:18]) + ("..." if len(ws) > 18 else "")}
        for _seg, ws in sentences
        if len(ws) > max_sentence_words
    ]

    return {
        "words": word_count,
        "sentences": sentence_count,
        "syllables": syllables,
        "avg_sentence_words": round(wps, 2),
        "flesch_reading_ease": round(fre, 2),
        "fk_grade": round(max(0.0, fk_grade), 2),
        "complex_word_pct": round((complex_words / word_count) * 100.0, 2),
        "long_sentences": long_sentences[:15],
    }
