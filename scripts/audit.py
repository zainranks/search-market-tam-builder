"""Classification audit of data/classified.csv: top rows per bucket and cluster, likely misses, likely over-trapping,
and identical-volume groups (close-variant candidates). Read-only; run it after every rules change.

Usage: python3 <skill>/scripts/audit.py [section ...] [--top N] [--project DIR] [--data DIR]
Sections (default: all): tam clusters unmatched ambiguous traps variants
'Possible misses' and 'possible over-trapping' use tam_config.json → audit.catalogue_token: a regex for the words
that mark a keyword as being about what the client sells (e.g. the product nouns of the niche).
"""
from __future__ import annotations

import argparse
import csv
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Dict, List

from tam_config import add_common_args, setup
from textnorm import fold_pattern

SECTIONS = ("tam", "clusters", "unmatched", "ambiguous", "traps", "variants")
TOP = 25
SMALL_TOP = 15
CLUSTER_TOP = 8
CLUSTERS_SHOWN = 12
VARIANT_MIN_MEMBERS = 3
VARIANT_GROUPS_SHOWN = 30
VARIANT_MEMBERS_SHOWN = 7
DEFAULT_VARIANT_MIN_SV = 100
IN_SCOPE = {"Core", "Adjacent"}
TAM_SIGNAL = {"Strong", "Contextual"}

Row = Dict[str, Any]
log = logging.getLogger("audit")


def sv(row: Row) -> float:
    return float(row["sv"]) if row.get("sv") else 0.0


def in_tam(row: Row) -> bool:
    return row["relevance"] in IN_SCOPE and row["signal"] in TAM_SIGNAL


def show(title: str, rows: List[Row], n: int) -> None:
    log.info("\n## %s — %s rows / %s SV", title, f"{len(rows):,}", f"{sum(map(sv, rows)):,.0f}")
    for r in sorted(rows, key=lambda r: -sv(r))[:n]:
        log.info("%9s | %-48s | %-12s | %-38s | %s/%s", f"{sv(r):,.0f}", r["keyword"][:48], r["rule_id"][:12],
                 r["cluster"][:38], r["relevance"], r["signal"])


def section_clusters(rows: List[Row], n: int) -> None:
    by: Dict[str, List[Row]] = defaultdict(list)
    for r in rows:
        if in_tam(r):
            by[r["cluster"]].append(r)
    ranked = sorted(by.items(), key=lambda kv: -sum(map(sv, kv[1])))
    log.info("\n## TAM clusters: %d (the %d largest by SV follow)", len(ranked), min(CLUSTERS_SHOWN, len(ranked)))
    for cluster, items in ranked[:CLUSTERS_SHOWN]:
        show(f"TAM cluster {cluster}", items, min(n, CLUSTER_TOP))


def section_variants(rows: List[Row], min_sv: float) -> None:
    groups: Dict[tuple, List[Row]] = defaultdict(list)
    for r in rows:
        if in_tam(r) and sv(r) >= min_sv:
            groups[(r["cluster"], sv(r))].append(r)
    multi = sorted(((k, v) for k, v in groups.items() if len(v) >= VARIANT_MIN_MEMBERS),
                   key=lambda kv: -kv[0][1] * len(kv[1]))
    log.info("\n## identical-volume groups in one cluster (≥%s SV, ≥%d members): %d — candidates for variants.acronyms "
             "/ variants.fold", f"{min_sv:,.0f}", VARIANT_MIN_MEMBERS, len(multi))
    for (cluster, volume), items in multi[:VARIANT_GROUPS_SHOWN]:
        log.info("%8s × %2d | %-30s | %s", f"{volume:,.0f}", len(items), cluster[:30],
                 " ; ".join(r["keyword"] for r in items[:VARIANT_MEMBERS_SHOWN]))


def sections(token: "re.Pattern[str]", top: int, min_sv: float) -> Dict[str, Callable[[List[Row]], None]]:
    has_token = lambda r: bool(token.search(r["norm"]))  # noqa: E731
    return {
        "tam": lambda rows: show("TOP IN-TAM", [r for r in rows if in_tam(r)], top),
        "clusters": lambda rows: section_clusters(rows, top),
        "unmatched": lambda rows: (
            show("UNMATCHED", [r for r in rows if not r["rule_id"]], top),
            show("UNMATCHED with a catalogue token (possible misses)",
                 [r for r in rows if not r["rule_id"] and has_token(r)], top)),
        "ambiguous": lambda rows: show("AMBIGUOUS (in-scope relevance, parked outside the TAM)",
                                       [r for r in rows if r["signal"] == "Ambiguous" and r["relevance"] in IN_SCOPE],
                                       top),
        "traps": lambda rows: (
            show("IRRELEVANT / OTHER SENSE with a catalogue token (possible over-trapping)",
                 [r for r in rows if r["relevance"] == "Irrelevant" and r["rule_id"] and has_token(r)], top),
            show("OWN BRAND", [r for r in rows if r["relevance"] == "Own brand"], SMALL_TOP),
            show("COMPETITOR BRAND", [r for r in rows if r["relevance"] == "Competitor brand"], SMALL_TOP),
            show("OUT OF CATALOGUE", [r for r in rows if r["relevance"] == "Out of catalogue"], SMALL_TOP)),
        "variants": lambda rows: section_variants(rows, min_sv),
    }


def load(path: Path) -> List[Row]:
    if not path.exists():
        raise SystemExit(f"{path} not found — run classify.py first")
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser)
    parser.add_argument("section", nargs="*", help=f"sections to show: {' '.join(SECTIONS)} (default: all)")
    parser.add_argument("--top", type=int, default=TOP, help="rows per list")
    parser.add_argument("--variant-min-sv", type=float, default=DEFAULT_VARIANT_MIN_SV)
    args = parser.parse_args()
    unknown = sorted(set(args.section) - set(SECTIONS))
    if unknown:
        parser.error(f"unknown section(s) {unknown}; choose from {' '.join(SECTIONS)}")
    cfg, paths = setup(args)
    rows = load(paths.data / "classified.csv")
    token = re.compile(fold_pattern(cfg.catalogue_token))
    table = sections(token, args.top, args.variant_min_sv)
    for name in args.section or SECTIONS:
        table[name](rows)


if __name__ == "__main__":
    main()
