"""Live mode: merge every cached DataForSEO pull into one de-duplicated keyword universe.

Usage: python3 <skill>/scripts/tam_merge.py [--project DIR] [--data DIR]
Reads  data/plan.csv (optional), data/raw/{suggestions,overview,ads_volume,ads_ideas,ads_gsc,ranked}, the tracked
       domains from tam_config.json (client + competitors) and the Search Console file.
Writes data/universe.csv — one row per normalised keyword (exact duplicates collapsed, variants kept)
       data/rankings.csv — one row per keyword × tracked domain (best organic position)
No API calls: run dataforseo_fetch.py first. File mode uses ingest_exports.py instead.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterator, Mapping, Tuple

from tam_config import add_common_args, setup
from universe_build import Universe, add_gsc, observation, write_universe

SEGMENT_SEP = " ·"          # seed segments are written "<code> · <name>"
FILE_SEP = "__"             # raw file names: <query id or target>__<page or offset>.json
Row = Dict[str, Any]
Pair = Tuple[Row, Row]
log = logging.getLogger("tam_merge")


def labs_obs(item: Mapping[str, Any], source: str) -> Row:
    info = item.get("keyword_info") or {}
    props = item.get("keyword_properties") or {}
    return observation(item.get("keyword") or "", source, sv=info.get("search_volume"),
                       kd=props.get("keyword_difficulty"), cpc=info.get("cpc"),
                       competition=info.get("competition_level"),
                       intent=(item.get("search_intent_info") or {}).get("main_intent"),
                       core_keyword=props.get("core_keyword"),
                       trend_yoy=(info.get("search_volume_trend") or {}).get("yearly"))


def ads_obs(row: Mapping[str, Any], source: str) -> Row:
    return observation(row.get("keyword") or "", source, sv=row.get("search_volume"), cpc=row.get("cpc"),
                       competition=row.get("competition"))


def load_json(path: Path) -> Row:
    return json.loads(path.read_text(encoding="utf-8"))


def read_suggestions(raw: Path, plan: Dict[str, Row]) -> Iterator[Pair]:
    for path in sorted((raw / "suggestions").glob("*.json")):
        seed = plan.get(path.name.split(FILE_SEP)[0], {})
        result = load_json(path)
        items = list(result.get("items") or [])
        if result.get("seed_keyword_data"):
            items.append(result["seed_keyword_data"])
        for item in items:
            yield labs_obs(item, "Labs suggestions"), seed


def read_overview(raw: Path, by_keyword: Dict[str, Row]) -> Iterator[Pair]:
    for path in sorted((raw / "overview").glob("*.json")):
        for item in load_json(path).get("items") or []:
            yield labs_obs(item, "Labs exact"), by_keyword.get(item.get("keyword", ""), {})


def read_ads(raw: Path, folder: str, source: str, by_keyword: Dict[str, Row], segments: Dict[str, Row]
             ) -> Iterator[Pair]:
    for path in sorted((raw / folder).glob("*.json")):
        segment = segments.get(path.stem.split("_")[0], {})
        for row in load_json(path).get("result") or []:
            seed = by_keyword.get(row.get("keyword", ""), {}) if source == "Ads seed volume" else segment
            yield ads_obs(row, source), seed


def read_ranked(raw: Path, domains: Dict[str, Row], universe: Universe) -> Iterator[Pair]:
    skipped = set()
    for path in sorted((raw / "ranked").glob("*.json")):
        target = path.name.split(FILE_SEP)[0]
        domain = domains.get(target)
        if domain is None:
            skipped.add(target)
            continue
        for item in load_json(path).get("items") or []:
            data = item.get("keyword_data") or {}
            serp = (item.get("ranked_serp_element") or {}).get("serp_item") or {}
            obs = labs_obs({**data, "keyword": data.get("keyword")}, "Competitor rankings")
            universe.rank(obs["keyword"], domain, serp.get("rank_group"), serp.get("etv"), serp.get("url") or "")
            yield obs, {}
    for target in sorted(skipped):
        log.warning("skipped raw/ranked/%s__*.json — %s is not a tracked domain in tam_config.json", target, target)


def load_plan(data: Path) -> Dict[str, Row]:
    path = data / "plan.csv"
    if not path.exists():
        log.info("no plan.csv — keyword origins come from rankings and Search Console only")
        return {}
    with path.open(encoding="utf-8") as fh:
        return {r["query_id"]: r for r in csv.DictReader(fh)}


def merge(cfg: Any, data: Path) -> Universe:
    raw = data / "raw"
    if not raw.exists():
        raise SystemExit(f"{raw} not found — run dataforseo_fetch.py first (or ingest_exports.py in file mode)")
    plan = load_plan(data)
    by_keyword = {r["keyword"]: r for r in plan.values()}
    segments = {r["segment"].split(SEGMENT_SEP)[0]: {"segment": r["segment"]} for r in plan.values()}
    domains = {d["target"]: d for d in cfg.tracked()}
    universe = Universe()
    readers = [read_suggestions(raw, plan), read_overview(raw, by_keyword),
               read_ads(raw, "ads_volume", "Ads seed volume", by_keyword, segments),
               read_ads(raw, "ads_ideas", "Ads ideas", by_keyword, segments), read_ranked(raw, domains, universe),
               read_ads(raw, "ads_gsc", "GSC query volume", by_keyword, segments)]
    for reader in readers:
        for obs, origin in reader:
            universe.add(obs, origin)
    add_gsc(universe, cfg)
    return universe


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser)
    cfg, paths = setup(parser.parse_args())
    write_universe(merge(cfg, paths.data), cfg, paths.data)


if __name__ == "__main__":
    main()
