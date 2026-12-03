"""Coverage audit: pull completeness, suspected misclassifications, and the top unmatched export keywords.

Usage: python3 <skill>/scripts/coverage_check.py [data/semrush_gap_<name>.csv] [--project DIR] [--data DIR]
1. Live mode: ranked_keywords rows pulled vs DataForSEO's total_count per tracked domain (was a pull cut short?).
   File mode: the export breakdown from data/ingest_report.json.
2. Each pattern in tam_config.json → audit.suspect_patterns: matching keywords in the universe and in the TAM.
3. Optionally, the highest-volume 'Unmatched' keywords of a semrush_gap CSV, to eyeball for missing rules.
Exits 3 when a pull is INCOMPLETE (re-pull before modelling).
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from typing import List

from dataforseo_fetch import EXIT_INCOMPLETE, completeness, log_completeness
from tam_config import Config, add_common_args, setup
from textnorm import fold_pattern
from wb_common import load_model, read_csv

TOP_N = 50
TOP_SUSPECT = 15
log = logging.getLogger("coverage")


def pull_completeness(cfg: Config, data: Path) -> int:
    raw = data / "raw" / "ranked"
    if raw.exists():
        return log_completeness(completeness(data / "raw", cfg.tracked()))
    report = data / "ingest_report.json"
    if not report.exists():
        log.info("no DataForSEO pulls and no ingest_report.json — run ingest_exports.py or dataforseo_fetch.py")
        return 0
    info = json.loads(report.read_text(encoding="utf-8"))
    log.info("file mode — exports ingested:")
    for f in info.get("files", []):
        log.info("  %-24s %s", f.get("domain") or f.get("kind"), f.get("reconciliation") or f"{f.get('rows', 0):,} rows")
    if info.get("domains_without_positions_export"):
        log.info("  no Positions export for: %s", ", ".join(info["domains_without_positions_export"]))
    return 0


def suspect_rows(cfg: Config, data: Path) -> None:
    if not cfg.suspect_patterns:
        log.info("no audit.suspect_patterns in tam_config.json")
        return
    rows = load_model(data)
    for label, pattern in cfg.suspect_patterns:
        rx = re.compile(fold_pattern(pattern))
        hits = [r for r in rows if rx.search(r["norm"])]
        tam = [r for r in hits if r["in_tam"]]
        log.info("%s: %d in universe, %d in TAM, TAM SV %s", label, len(hits), len(tam),
                 f"{sum(r['sv'] for r in tam):,.0f}")
        for r in sorted(tam, key=lambda r: -r["sv"])[:TOP_SUSPECT]:
            log.info("  %7s  %-60s %s", f"{r['sv']:,.0f}", r["keyword"][:60], r["cluster"][:40])


def unmatched_sample(path: Path) -> None:
    rows = [r for r in read_csv(path) if r["scope"] == "Unmatched"]
    log.info("top %d unmatched keywords from %s (export SV, position):", TOP_N, path.name)
    for r in sorted(rows, key=lambda r: -int(r["semrush_sv"] or 0))[:TOP_N]:
        log.info("  %7s  pos %3s  %s", f"{int(r['semrush_sv'] or 0):,}", r["position"], r["keyword"])


def main(argv: List[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser)
    parser.add_argument("gap_csv", nargs="?", type=Path, help="a data/semrush_gap_<name>.csv")
    args = parser.parse_args(argv)
    cfg, paths = setup(args)
    incomplete = pull_completeness(cfg, paths.data)
    suspect_rows(cfg, paths.data)
    if args.gap_csv:
        unmatched_sample(args.gap_csv)
    if incomplete:
        log.info("%d INCOMPLETE pull(s): re-pull before saying anything about coverage", incomplete)
    return EXIT_INCOMPLETE if incomplete else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
