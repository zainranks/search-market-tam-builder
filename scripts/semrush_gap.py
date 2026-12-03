"""Compare one domain's Semrush Organic Positions export with the keyword universe (data/model.csv).

Usage: python3 <skill>/scripts/semrush_gap.py <export.xlsx|csv> "<tracked name>" [--project DIR] [--data DIR]
Reports: export rows by Position Type and the reconciliation (rows = Organic unique + feature-only + duplicate/other
rows); Organic unique keywords vs the universe and vs the rankings already held for that domain; and how the
keywords missing from the universe would classify under the current rules (would they enter the TAM?).
Writes data/semrush_gap_<name>.csv with every missing keyword and its would-be classification.
The export is untrusted: it is opened read-only (values only) and never executed.
"""
from __future__ import annotations

import argparse
import csv
import logging
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

from classify import classify_row, load_rules
from ingest_exports import POSITIONS, Breakdown, ExportError, is_ranked, kind_of, position_rows, read_table
from tam_config import Config, add_common_args, setup
from wb_common import is_true, read_csv

IN_SCOPE = ("Core", "Adjacent")
TAM_SIGNALS = ("Strong", "Contextual")
IN_TAM, UNMATCHED = "In TAM", "Unmatched"
TOP_N = 40
PAGE_ONE = 10
log = logging.getLogger("semrush_gap")
Best = Tuple[str, int, int, str]          # keyword, best position, search volume, URL


def read_export(path: Path) -> Tuple[Dict[str, Best], Breakdown]:
    """Best Organic position per normalised keyword, plus the row breakdown; validates the header first."""
    try:
        header, rows = read_table(path)
        if kind_of(path, header) != POSITIONS:
            raise ExportError(f"{path.name}: a keyword export, not an Organic Positions export")
    except ExportError as exc:
        raise SystemExit(str(exc)) from exc
    best: Dict[str, Best] = {}
    breakdown = Breakdown()
    for r in position_rows(header, rows):
        breakdown.add(r)
        if is_ranked(r) and (r["norm"] not in best or r["position"] < best[r["norm"]][1]):
            best[r["norm"]] = (r["keyword"], r["position"], r["metrics"]["sv"] or 0, r["url"])
    log.info("export rows by Position Type: %s", dict(breakdown.by_type))
    log.info("%s", breakdown.line())
    return best, breakdown


def scope_of(row: Dict[str, str]) -> str:
    if is_true(row["in_tam"]):
        return IN_TAM
    return UNMATCHED if not row["rule_id"] else row["outside_reason"]


def would_be(norm: str, rules: List[dict], cfg: Config) -> Dict[str, str]:
    c = classify_row(norm, rules, cfg.unmatched)
    in_tam = c.get("relevance") in IN_SCOPE and c.get("signal") in TAM_SIGNALS
    scope = IN_TAM if in_tam else (UNMATCHED if not c.get("rule_id") else c.get("relevance", ""))
    return {"scope": scope, "segment": c.get("segment", ""), "cluster": c.get("cluster", ""),
            "relevance": c.get("relevance", ""), "signal": c.get("signal", "")}


def tally(label: str, groups: Dict[str, List[Tuple[int, int]]]) -> None:
    log.info("%s", label)
    for scope, items in sorted(groups.items(), key=lambda g: -len(g[1])):
        log.info("  %-40s kw %6d   export SV %12s", scope, len(items), f"{sum(i[0] for i in items):,}")


def report(export: Dict[str, Best], name: str, cfg: Config, data: Path) -> List[dict]:
    model_path = data / "model.csv"
    if not model_path.exists():
        raise SystemExit(f"{model_path} not found — run classify.py and tam_model.py first")
    model = {r["norm"]: r for r in read_csv(model_path)}
    held = {r["norm"] for r in read_csv(data / "rankings.csv") if r["domain"] == name}
    log.info("%s — export Organic unique %d · rankings held %d · in both %d", name, len(export), len(held),
             len(set(export) & held))
    present: Dict[str, List[Tuple[int, int]]] = defaultdict(list)
    for norm, (_, pos, sv, _) in export.items():
        if norm in model:
            present[scope_of(model[norm])].append((sv, pos))
    tally(f"export keywords already in the universe: {sum(len(v) for v in present.values())}", present)
    rules = load_rules(cfg.rules_dir, strict=True)
    missing_rows, groups = [], defaultdict(list)
    for norm, (kw, pos, sv, url) in export.items():
        if norm in model:
            continue
        cls = would_be(norm, rules, cfg)
        groups[cls["scope"]].append((sv, pos))
        missing_rows.append({"keyword": kw, "norm": norm, "position": pos, "semrush_sv": sv, "url": url, **cls})
    tally(f"export keywords missing from the universe: {len(missing_rows)} (current rules applied)", groups)
    return missing_rows


def show_tam_gap(rows: List[dict]) -> None:
    tam = sorted((r for r in rows if r["scope"] == IN_TAM), key=lambda r: -r["semrush_sv"])
    page_one = sum(1 for r in tam if r["position"] <= PAGE_ONE)
    log.info("missing keywords that would enter the TAM: %d (SV %s), %d of them on page 1 for this domain",
             len(tam), f"{sum(r['semrush_sv'] for r in tam):,}", page_one)
    for r in tam[:TOP_N]:
        log.info("  %7s  pos %3d  %-45s %s", f"{r['semrush_sv']:,}", r["position"], r["keyword"], r["cluster"][:40])


def write_gap(path: Path, rows: List[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["keyword"])
        writer.writeheader()
        writer.writerows(rows)
    log.info("→ %s", path)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser)
    parser.add_argument("export", type=Path)
    parser.add_argument("name", help="tracked domain name as in tam_config.json (client or competitor)")
    args = parser.parse_args()
    cfg, paths = setup(args)
    names = [d["name"] for d in cfg.tracked()]
    if args.name not in names:
        raise SystemExit(f"unknown name {args.name!r}; one of {names}")
    if not args.export.exists():
        raise SystemExit(f"{args.export}: not found")
    export, _ = read_export(args.export.resolve())
    rows = report(export, args.name, cfg, paths.data)
    show_tam_gap(rows)
    write_gap(paths.data / f"semrush_gap_{args.name.replace(' ', '_')}.csv", rows)


if __name__ == "__main__":
    main()
