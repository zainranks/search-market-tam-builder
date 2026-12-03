"""Keyword normalisation shared by every TAM script.

Removes exact duplicates only: Unicode NFKC, lowercase, and for Arabic script unify alef forms, ta-marbuta,
ya / hamza seats and strip diacritics and tatweel; punctuation becomes a space. Variants keep their own row.
Latin-script keywords only lose casing and punctuation. The Arabic folding touches Arabic characters only, so it
is safe for every market.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, Mapping, Optional, Pattern, Sequence

ALEF_RE = re.compile("[أإآٱ]")
DIACRITICS_RE = re.compile("[ً-ْٰـ]")
PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
CHAR_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})
BASE_SCRIPT = "Latin"

# Script name → character class. Extend here (generically) when a market needs another script.
SCRIPTS: Dict[str, Pattern[str]] = {
    "Latin": re.compile("[A-Za-z]"),
    "Arabic": re.compile("[؀-ۿ]"),
    "Hebrew": re.compile("[֐-׿]"),
    "Cyrillic": re.compile("[Ѐ-ӿ]"),
    "Greek": re.compile("[Ͱ-Ͽ]"),
    "Devanagari": re.compile("[ऀ-ॿ]"),
    "Thai": re.compile("[฀-๿]"),
    "Han": re.compile("[一-鿿]"),
    "Hangul": re.compile("[가-힯]"),
    "Kana": re.compile("[぀-ヿ]"),
}
DEFAULT_LANGUAGES = ({"code": "en", "name": "English", "script": "Latin"},)


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower()
    t = ALEF_RE.sub("ا", t).replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي")
    t = DIACRITICS_RE.sub("", t)
    t = PUNCT_RE.sub(" ", t)
    return " ".join(t.split())


def fold_pattern(pattern: str) -> str:
    """Applies the same Arabic character folding to a regex, so rules may be written in natural spelling."""
    return pattern.translate(CHAR_FOLD)


def base_language(languages: Sequence[Mapping[str, str]]) -> Mapping[str, str]:
    """The Latin-script language of the market (else the last one listed): the 'no other script' answer."""
    return next((lang for lang in languages if lang["script"] == BASE_SCRIPT), languages[-1])


def language_of(text: str, languages: Optional[Sequence[Mapping[str, str]]] = None) -> str:
    """Script-based language label: '<Language>', '<Language> + Latin' when mixed with Latin, else the base
    language. Two languages that share a script cannot be told apart this way; the base one wins."""
    langs = list(languages or DEFAULT_LANGUAGES)
    base = base_language(langs)
    for lang in langs:
        if lang is base or lang["script"] == base["script"]:
            continue
        if SCRIPTS[lang["script"]].search(text):
            mixed = base["script"] == BASE_SCRIPT and SCRIPTS[BASE_SCRIPT].search(text)
            return f"{lang['name']} + {BASE_SCRIPT}" if mixed else lang["name"]
    return base["name"]


def language_code_of(text: str, languages: Sequence[Mapping[str, str]]) -> str:
    """API language code for a keyword: the first non-base language whose script appears, else the base code."""
    base = base_language(languages)
    for lang in languages:
        if lang is not base and lang["script"] != base["script"] and SCRIPTS[lang["script"]].search(text):
            return lang["code"]
    return base["code"]
