"""Close-variant grouping for the TAM dedup.

Google Ads prices a group of close variants with one shared volume ("erp", "e r p", "enterprise resource
planning"). Summing them counts the same searches several times. Two keywords are treated as one demand when they
share the SAME volume, sit in the SAME cluster and scope, and reduce to the SAME canonical token set — the
differences Google itself treats as close variants: word order, plurals, articles and function words, and
abbreviations. The niche-specific lists (acronyms, folds, extra filler words) come from tam_config.json → variants;
function words per language and the Arabic prefix / English plural rules live here.
Keywords that add a word are NOT merged: equal volume there is usually a bucket coincidence, not one search.
Every row keeps its own line; only the dedup volume column changes.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Dict, FrozenSet, Iterable, List, Mapping, Pattern, Sequence, Tuple

Row = Dict[str, Any]

MIN_STEM = 3
AR_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال")
FUNCTION_WORDS: Mapping[str, Tuple[str, ...]] = {
    "en": ("s", "it", "of", "the", "and", "for", "a", "an", "in", "to", "with", "on", "is", "are"),
    "ar": ("في", "من", "على", "عن", "مع", "الي", "او", "و", "ل", "ب", "هو", "هي"),
    "fr": ("le", "la", "les", "de", "des", "du", "et", "pour", "en", "un", "une", "a"),
    "de": ("der", "die", "das", "und", "fur", "für", "mit", "von", "ein", "eine", "im", "in"),
    "es": ("el", "la", "los", "las", "de", "del", "y", "para", "en", "un", "una", "con"),
}
PLURAL_IES, PLURAL_S = "ies", "s"
# A keyword whose volume came straight from a keyword-volume source makes the clearest representative label.
REPRESENTATIVE_SOURCES = ("Ads seed volume", "GSC query volume", "Keyword export")


class VariantRules:
    """Compiled close-variant rules for one market."""

    def __init__(self, acronyms: Sequence[Tuple[str, str]], fold: Mapping[str, str], filler: Iterable[str],
                 language_codes: Iterable[str] = ("en",)) -> None:
        self.acronyms: List[Tuple[Pattern[str], str]] = [(re.compile(p), r) for p, r in acronyms]
        self.fold = dict(fold)
        words = {w for code in language_codes for w in FUNCTION_WORDS.get(code, ())}
        self.filler = frozenset(words | set(filler))

    def canonical_token(self, token: str) -> str:
        for prefix in AR_PREFIXES:
            if token.startswith(prefix) and len(token) - len(prefix) >= MIN_STEM:
                token = token[len(prefix):]
                break
        token = self.fold.get(token, token)
        if token.isascii() and len(token) > MIN_STEM:
            if token.endswith(PLURAL_IES):
                return token[:-len(PLURAL_IES)] + "y"
            if token.endswith(PLURAL_S) and not token.endswith("ss"):
                return token[:-1]
        return token

    def canonical_tokens(self, norm: str) -> FrozenSet[str]:
        text = f" {norm} "
        for pattern, replacement in self.acronyms:
            text = pattern.sub(replacement, text)
        tokens = text.split()
        if len(tokens) > 1 and all(len(t) == 1 for t in tokens):      # "e r p" → "erp"
            tokens = ["".join(tokens)]
        return frozenset(t for t in map(self.canonical_token, tokens) if t not in self.filler)

    def key(self, row: Row) -> Tuple[str, float, bool, FrozenSet[str]]:
        return row["cluster"], row["sv"], row["in_tam"], self.canonical_tokens(row["norm"])


def mark_close_variants(rows: List[Row], rules: VariantRules) -> None:
    """Sets variant_of / dedup_sv / tam_dedup_sv on every row; the representative (most client clicks, then a
    directly priced keyword, then the shortest) keeps the volume, the others point to it."""
    groups: Dict[tuple, List[Row]] = defaultdict(list)
    order = sorted(rows, key=lambda r: (-r["client_clicks"], r.get("sv_source") not in REPRESENTATIVE_SOURCES,
                                        len(r["keyword"]), r["keyword"]))
    for row in order:
        row["variant_of"] = ""
        if row["sv"] > 0:
            groups[rules.key(row)].append(row)
    for members in groups.values():
        for row in members[1:]:
            row["variant_of"] = members[0]["keyword"]
    for row in rows:
        row["dedup_sv"] = 0 if row["variant_of"] else row["sv"]
        row["tam_dedup_sv"] = row["dedup_sv"] if row["in_tam"] else 0


def rules_from_config(cfg: Any) -> VariantRules:
    return VariantRules(cfg.acronyms, cfg.fold, cfg.filler, [lang["code"] for lang in cfg.languages])
