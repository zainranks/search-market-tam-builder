"""Shared keyword-universe builder for tam_merge.py (live mode) and ingest_exports.py (file mode).

Observations from any source are folded into one row per normalised keyword (exact duplicates collapsed,
variants kept) and one best-position row per keyword × tracked domain. Writes data/universe.csv and
data/rankings.csv atomically.
"""
from __future__ import annotations

import csv
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from tam_config import Config
from textnorm import language_of, normalise

# Lower = more trusted volume (a live 12-month average beats a cached copy).
SV_RANK = {"Ads seed volume": 0, "GSC query volume": 0, "Keyword export": 0, "Ads ideas": 1, "Labs exact": 2,
           "Labs suggestions": 3, "Competitor rankings": 4, "Positions export": 4, "GSC query": 5}
# Lower = stronger claim on a keyword's origin (which seed/segment surfaced it first).
ORIGIN_RANK = {"Labs suggestions": 0, "Labs exact": 0, "Ads seed volume": 0, "Keyword export": 0, "Ads ideas": 1,
               "Competitor rankings": 2, "Positions export": 2, "GSC query volume": 3, "GSC query": 3}
FALLBACK_ORIGINS = ("Competitor rankings", "Positions export", "Keyword export")
NO_ORIGIN = "Search Console"
UNSET_RANK = 99
ETV_DECIMALS = 2
GSC_SOURCE = "GSC query"
UNIVERSE_FIELDS = ["keyword", "norm", "language", "sv", "sv_source", "kd", "cpc", "competition", "intent",
                   "core_keyword", "trend_yoy", "words", "sources", "origin_type", "origin_seed_id",
                   "origin_seed", "origin_segment", "origin_cluster", "variants", "domains_ranking"]
RANKING_FIELDS = ["norm", "keyword", "domain", "target", "pool", "rank", "etv", "url"]
OPTIONAL_FIELDS = ("kd", "intent", "core_keyword", "trend_yoy", "competition")

Row = Dict[str, Any]
log = logging.getLogger("universe")


def observation(keyword: str, source: str, **metrics: Any) -> Row:
    """One keyword sighting: sv, kd, cpc, competition, intent, core_keyword, trend_yoy (None when unknown)."""
    if source not in SV_RANK:
        raise ValueError(f"unknown observation source {source!r}")
    return {"keyword": keyword or "", "source": source, "sv": metrics.get("sv"), "kd": metrics.get("kd"),
            "cpc": metrics.get("cpc"), "competition": metrics.get("competition"), "intent": metrics.get("intent"),
            "core_keyword": metrics.get("core_keyword"), "trend_yoy": metrics.get("trend_yoy")}


@dataclass
class Universe:
    keywords: Dict[str, Row] = field(default_factory=dict)
    rankings: Dict[Tuple[str, str], Row] = field(default_factory=dict)
    counts: Dict[str, int] = field(default_factory=dict)

    def add(self, obs: Row, origin: Optional[Mapping[str, Any]] = None) -> None:
        self.counts[obs["source"]] = self.counts.get(obs["source"], 0) + 1
        upsert(self.keywords, obs, origin or {})

    def rank(self, keyword: str, domain: Mapping[str, Any], rank: Optional[int], etv: Optional[float],
             url: str) -> None:
        record_ranking(self.rankings, keyword, domain, rank, etv, url)


def new_row(norm: str, keyword: str) -> Row:
    return {"norm": norm, "keyword": keyword, "sv": None, "sv_source": "", "sources": set(), "variants": set(),
            "origin_type": "", "origin_rank": UNSET_RANK, "sv_rank": UNSET_RANK}


def upsert(universe: Dict[str, Row], obs: Row, origin: Mapping[str, Any]) -> None:
    norm = normalise(obs["keyword"])
    if not norm:
        return
    row = universe.get(norm)
    if row is None:
        row = universe[norm] = new_row(norm, obs["keyword"])
    row["variants"].add(obs["keyword"])
    row["sources"].add(obs["source"])
    sv, sv_rank = obs["sv"], SV_RANK[obs["source"]]
    if sv is not None and (sv_rank < row["sv_rank"] or (sv_rank == row["sv_rank"] and sv > row["sv"])):
        row.update(sv=sv, sv_source=obs["source"], sv_rank=sv_rank, keyword=obs["keyword"])
    for name in OPTIONAL_FIELDS:
        if row.get(name) is None and obs.get(name) is not None:
            row[name] = obs[name]
    if obs.get("cpc") is not None:
        row["cpc"] = max(row.get("cpc") or 0, obs["cpc"])
    rank = ORIGIN_RANK[obs["source"]]
    if origin and rank < row["origin_rank"]:
        row.update(origin_rank=rank, origin_type=obs["source"], origin_seed_id=origin.get("seed_id", ""),
                   origin_seed=origin.get("keyword", ""), origin_segment=origin.get("segment", ""),
                   origin_cluster=origin.get("cluster", ""))


def record_ranking(rankings: Dict[Tuple[str, str], Row], keyword: str, domain: Mapping[str, Any],
                   rank: Optional[int], etv: Optional[float], url: str) -> None:
    """Keeps the best (lowest) position per normalised keyword × domain."""
    key = (normalise(keyword), domain["target"])
    current = rankings.get(key)
    if not key[0] or rank is None or (current and current["rank"] <= rank):
        return
    rankings[key] = {"norm": key[0], "keyword": keyword, "domain": domain["name"], "target": domain["target"],
                     "pool": domain["pool"], "rank": rank, "etv": round(etv or 0, ETV_DECIMALS), "url": url or ""}


def fallback_origin(sources: Sequence[str]) -> str:
    return next((s for s in FALLBACK_ORIGINS if s in sources), NO_ORIGIN)


def finalise(universe: Universe, languages: Sequence[Mapping[str, str]]) -> List[Row]:
    ranking_counts: Dict[str, int] = {}
    for norm, _target in universe.rankings:
        ranking_counts[norm] = ranking_counts.get(norm, 0) + 1
    rows = [{**row, "language": language_of(row["keyword"], languages), "words": len(row["norm"].split()),
             "sources": " + ".join(sorted(row["sources"])), "variants": len(row["variants"]),
             "origin_type": row["origin_type"] or fallback_origin(row["sources"]),
             "domains_ranking": ranking_counts.get(row["norm"], 0)}
            for row in universe.keywords.values()]
    return sorted(rows, key=lambda r: -(r["sv"] or 0))


def gsc_queries(cfg: Config) -> Iterator[str]:
    """Distinct Search Console queries, so the client's clicks always have a universe row to land on."""
    if cfg.gsc_file is None:
        return
    with cfg.gsc_file.open(encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if "Query" not in (reader.fieldnames or []):
            raise SystemExit(f"{cfg.gsc_file}: no 'Query' column (a Search Console Queries export is needed)")
        yield from dict.fromkeys(row["Query"] for row in reader if (row.get("Query") or "").strip())


def add_gsc(universe: Universe, cfg: Config) -> None:
    for query in gsc_queries(cfg):
        universe.add(observation(query, GSC_SOURCE))


def write_csv(path: Path, fields: List[str], rows: List[Row]) -> None:
    """Atomic write: readers running in parallel never see a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)


def write_universe(universe: Universe, cfg: Config, data: Path) -> List[Row]:
    rows = finalise(universe, cfg.languages)
    write_csv(data / "universe.csv", UNIVERSE_FIELDS, rows)
    ranked = sorted(universe.rankings.values(), key=lambda r: (r["norm"], r["rank"]))
    write_csv(data / "rankings.csv", RANKING_FIELDS, ranked)
    log.info("Raw observations: %s", " · ".join(f"{k} {v:,}" for k, v in universe.counts.items()))
    log.info("Universe: %s unique keywords · SV sum %s · rankings %s → universe.csv, rankings.csv",
             f"{len(rows):,}", f"{sum(r['sv'] or 0 for r in rows):,}", f"{len(ranked):,}")
    return rows
