"""Click-through rate (CTR) by position band — the assumption that turns a ranking into clicks.

Three bases over the same 13 position bands:
  1. Tool-implied: median of (estimated traffic ÷ search volume) over the ranking rows of non-brand keywords with
     SV ≥ min_sv — the curve the keyword tool's own traffic model applies to this market.
  2. Client Search Console: Σclicks ÷ Σimpressions per band of average position, non-brand queries.
  3. Benchmark: an editable curve from the config (public CTR studies) — an assumption, not data.
The workbook recomputes 1 and 2 with formulas from its Rankings Data and GSC Data sheets; this module computes the
same numbers in Python so model.csv and the workbook agree at the default basis.
"""
from __future__ import annotations

import statistics
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

BANDS: Tuple[Tuple[int, int], ...] = tuple((p, p) for p in range(1, 11)) + ((11, 20), (21, 50), (51, 100))
DEFAULT_BASIS = 1                   # 1-based, as in the workbook's CHOOSE()
BRAND_RELEVANCE = ("Competitor brand", "Own brand")
HALF_STEP = 0.5                     # Search Console positions are averages: band [lo − 0.5, hi + 0.5)
PAGE_ONE = 10

Curve = List[float]


def basis_names(tool: str, client: str) -> Tuple[str, str, str]:
    return (f"{tool}-implied", f"{client} Search Console", "Benchmark (editable)")


def band_of(rank: float) -> Optional[int]:
    """Band index for an integer rank; None outside 1–100."""
    return next((i for i, (lo, hi) in enumerate(BANDS) if lo <= rank <= hi), None)


def gsc_band_of(position: float) -> Optional[int]:
    """Band index for an average position (Search Console), rounding half up as the workbook's SUMIFS bounds do."""
    return next((i for i, (lo, hi) in enumerate(BANDS) if lo - HALF_STEP <= position < hi + HALF_STEP), None)


def ctr(rank: Optional[float], curve: Sequence[float]) -> float:
    if rank is None:
        return 0.0
    index = band_of(rank)
    return curve[index] if index is not None else 0.0


def tool_implied(rankings: Iterable[Mapping[str, Any]], sv: Mapping[str, float], relevance: Mapping[str, str],
                 min_sv: int) -> Tuple[Curve, List[int]]:
    """Median etv ÷ SV per band and the number of ranking rows behind each median."""
    ratios: List[List[float]] = [[] for _ in BANDS]
    for row in rankings:
        volume = sv.get(row["norm"], 0.0)
        index = band_of(int(row["rank"]))
        if volume >= min_sv and volume > 0 and relevance.get(row["norm"]) not in BRAND_RELEVANCE \
                and index is not None:
            ratios[index].append(float(row["etv"] or 0) / volume)
    return [statistics.median(r) if r else 0.0 for r in ratios], [len(r) for r in ratios]


def is_brand_query(query: str, brand_terms: Sequence[str]) -> bool:
    text = query.lower()
    return any(term in text for term in brand_terms)


def search_console(rows: Iterable[Mapping[str, str]], brand_terms: Sequence[str]) -> Tuple[Curve, List[float]]:
    """Non-brand CTR per band and the impressions behind each rate."""
    clicks, impressions = [0.0] * len(BANDS), [0.0] * len(BANDS)
    for row in rows:
        index = gsc_band_of(float(row["Position"]))
        if index is None or is_brand_query(row["Query"], brand_terms):
            continue
        clicks[index] += float(row["Clicks"])
        impressions[index] += float(row["Impressions"])
    return [c / i if i else 0.0 for c, i in zip(clicks, impressions)], impressions


def build_curves(rankings: List[Mapping[str, Any]], sv: Mapping[str, float], relevance: Mapping[str, str],
                 gsc_rows: List[Mapping[str, str]], brand_terms: Sequence[str], benchmark: Sequence[float],
                 min_sv: int, names: Sequence[str]) -> Dict[str, Any]:
    implied, implied_rows = tool_implied(rankings, sv, relevance, min_sv)
    gsc, gsc_impressions = search_console(gsc_rows, brand_terms)
    curves = [implied, gsc, list(benchmark)]
    return {"bands": [list(b) for b in BANDS], "tool_implied": implied, "tool_implied_rows": implied_rows,
            "search_console": gsc, "search_console_impressions": gsc_impressions, "benchmark": list(benchmark),
            "basis": DEFAULT_BASIS, "basis_names": list(names), "selected": curves[DEFAULT_BASIS - 1],
            "page_one": [sum(c[:PAGE_ONE]) for c in curves]}
