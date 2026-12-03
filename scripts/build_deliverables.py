"""Build the three TAM workbooks from <data>/model.csv (tam_model.py output).

Usage: python3 <skill>/scripts/build_deliverables.py [--only model|clusters|list] [--limit N]
                                                    [--project DIR] [--data DIR] [--out DIR]
  --limit N   truncated twin: half the N rows from the TAM and half from outside, highest volume first — identical
              formulas on fewer rows, for the recalculation check (verify.py)
Writes <out>/<slug>_Search_Market_Model[_TWIN_N].xlsx (formula mode), <out>/<slug>_Keyword_Clusters[_TWIN_N].xlsx,
       <out>/<slug>_Keyword_List_SV_KD[_TWIN_N].xlsx and <data>/reconcile[_TWIN_N].json (expected values in code).
Whole-market traffic per domain (Competitor Summary): <data>/domain_traffic.json {target: traffic} if present
(ingest_exports.py writes it), else the cached live pull <data>/raw/ranked_count/<target>__0.json.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import openpyxl

from classify import RuleError, load_rules
from expectations import expected_values, write_expected
from methodology_text import methodology_sections
from tam_config import Config, Paths, add_common_args, setup
from tam_model import read_gsc
from textnorm import base_language
from wb_common import Row, group_by, load_model, opt_num, read_csv
from wb_dashboard import DASHBOARD, write_dashboard
from wb_detail_sheets import METHODOLOGY, scope_value, write_entity_sheets, write_methodology, write_segmentation
from wb_inputs import (ASSUMPTIONS, CODES, GSC, RANKINGS, to_int, validate_gsc, write_assumptions, write_codes,
                       write_gsc, write_rankings)
from wb_market_sheets import (CS_SHEET, OPP_SHEET, SD_SHEET, write_competitor_summary, write_opportunities,
                              write_segment_domain)
from wb_names import FLAG_PREFIX, KU_SHEET, RANK_PREFIX, Layout, Registry, add_names
from wb_tables import set_language
from wb_universe import ku_order, write_keyword_universe
from wb_value_books import build_clusters, build_keyword_list

HEAD_SHEETS = [DASHBOARD, CODES, ASSUMPTIONS, "Segmentation", SD_SHEET, CS_SHEET, OPP_SHEET]
TAIL_SHEETS = [KU_SHEET, RANKINGS, GSC, METHODOLOGY]
BIG_NAME_MIN_RATIO = 2.0          # whole-market traffic ≥ 2× TAM clicks before the Dashboard calls a domain "big"
DOMAIN_TRAFFIC = "domain_traffic.json"
log = logging.getLogger("build")


# ── stats for the Methodology sheet ──────────────────────────────────────────

def spend_stats(data: Path) -> Row:
    calls: Counter = Counter()
    spend = 0.0
    path = data / "ledger.csv"
    for row in read_csv(path) if path.exists() else []:
        calls[row["endpoint"]] += 1
        spend += float(row["cost"] or 0)
    return {"calls": dict(calls.most_common()), "spend": spend}


def subdomain_stats(cfg: Config, rankings: Sequence[Row]) -> List[Tuple[str, int, int]]:
    """(competitor, rows on its sub-domains, all its rows) for every competitor with a subdomain_pattern."""
    out = []
    for c in cfg.competitors:
        if not c.subdomain_pattern:
            continue
        urls = [r.get("url") or "" for r in rankings if r["domain"] == c.name]
        pattern = re.compile(c.subdomain_pattern)
        out.append((c.name, sum(1 for u in urls if pattern.match(u)), len(urls)))
    return out


def rule_stats(cfg: Config, rows: Sequence[Row]) -> Row:
    try:
        rules = load_rules(cfg.rules_dir, strict=True)
    except RuleError as exc:  # a rule module is mid-edit: fall back to the rules that actually fired
        log.warning("rule modules not loadable (%s); counting fired rules instead", exc)
        return {"rules": len({r["rule_id"] for r in rows if r["rule_id"]}), "rule_modules": 0, "tiers": ""}
    tiers = sorted({r["tier"] for r in rules})
    return {"rules": len(rules), "rule_modules": len({r["module"] for r in rules}),
            "tiers": " → ".join(str(t) for t in tiers)}


def client_stats(rows: Sequence[Row], gsc_rows: Sequence[Row], months: int) -> Row:
    tam = [r for r in rows if r["in_tam"]]
    clicks = sum(to_int(r["Clicks"]) for r in gsc_rows)
    s = {"gsc_rows": len(gsc_rows), "gsc_queries": len({r["Query"] for r in gsc_rows}), "gsc_clicks_total": clicks,
         "gsc_clicks_month": clicks / months, "client_in_tam": sum(r["client_clicks"] for r in tam),
         "client_brand": sum(r["client_clicks"] for r in rows if r["relevance"] == "Own brand")}
    s["client_other"] = s["gsc_clicks_month"] - s["client_in_tam"] - s["client_brand"]
    return s


def market_stats(rows: Sequence[Row], cfg: Config) -> Row:
    tam = [r for r in rows if r["in_tam"]]
    source_rows: Counter = Counter()
    for r in rows:
        source_rows.update(s for s in r["sources"].split(" + ") if s)
    pools: Dict[str, List[str]] = {}
    for d in cfg.tracked():
        pools.setdefault(d["pool"], []).append(d["name"])
    top = max(tam, key=lambda r: r["sv"], default=None)
    s = {"universe": len(rows), "tracked": len(cfg.competitors) + 1, "source_rows": dict(source_rows.most_common()),
         "tam": sum(r["sv"] for r in tam), "tam_dedup": sum(r["tam_dedup_sv"] for r in rows), "tam_kw": len(tam),
         "ambiguous_sv": sum(r["sv"] for r in rows if r["outside_reason"].startswith("Ambiguous")),
         "null_sv": sum(1 for r in rows if not r["sv_source"]),
         "kd_cov": sum(1 for r in tam if r["kd"]) / len(tam) if tam else 0,
         "pools": "; ".join(f"{p} ({', '.join(n)})" for p, n in pools.items()),
         "unconfirmed": ", ".join(c.target for c in cfg.competitors if not c.confirmed) or "none",
         "code_example": f"{top['code']} = {top['group']} › {top['cluster']}" if top else ""}
    s["dedup_cut"] = 1 - s["tam_dedup"] / s["tam"] if s["tam"] else 0
    return s


def compute_stats(rows: List[Row], cfg: Config, paths: Paths, gsc_rows: Sequence[Row],
                  rankings: Sequence[Row]) -> Row:
    curves = json.loads((paths.data / "ctr_curves.json").read_text(encoding="utf-8"))
    plan = paths.data / "plan.csv"
    return {**spend_stats(paths.data), **market_stats(rows, cfg), **client_stats(rows, gsc_rows, cfg.gsc_months),
            **rule_stats(cfg, rows), "subdomains": subdomain_stats(cfg, rankings), "page_one": curves["page_one"],
            "seeds": len(read_csv(plan)) if plan.exists() else 0}


# ── whole-market traffic and the "big name" finding ──────────────────────────

def read_traffic_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    traffic = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(traffic, dict):
        raise SystemExit(f"{path}: expected an object {{target domain: monthly traffic}}")
    return traffic


def domain_etv(cfg: Config, paths: Paths) -> Dict[str, Optional[float]]:
    """Whole-market organic traffic per tracked domain (all keywords, not just the TAM)."""
    traffic = read_traffic_file(paths.data / DOMAIN_TRAFFIC)
    out: Dict[str, Optional[float]] = {}
    for d in cfg.tracked():
        if d["target"] in traffic:
            out[d["name"]] = opt_num(traffic[d["target"]])
            continue
        path = paths.raw / "ranked_count" / f"{d['target']}__0.json"
        if not path.exists():
            log.warning("no whole-market traffic for %s (%s or %s)", d["target"], DOMAIN_TRAFFIC, path.name)
            out[d["name"]] = None
            continue
        metrics = (json.loads(path.read_text(encoding="utf-8")).get("metrics") or {}).get("organic") or {}
        out[d["name"]] = opt_num(metrics.get("etv"))
    return out


def pick_big_name(etv: Dict[str, Optional[float]], tam_clicks: Dict[str, float], competitors: Sequence[str],
                  override: str = "") -> Optional[str]:
    """The competitor whose whole-market traffic is the largest multiple of its TAM clicks (≥ the minimum).
    tam_config.json → text.big_name overrides the pick (it must still have traffic and TAM clicks)."""
    ratios = {n: (etv.get(n) or 0) / tam_clicks[n] for n in competitors if tam_clicks.get(n, 0) > 0}
    if override:
        return override if ratios.get(override, 0) > 0 else None
    best = max(ratios, key=lambda n: ratios[n], default=None)
    return best if best is not None and ratios[best] >= BIG_NAME_MIN_RATIO else None


# ── workbook 1: market model ─────────────────────────────────────────────────

def model_inputs(rows: List[Row]) -> Tuple[List[str], List[Tuple[str, str, int]], List[str]]:
    """Segments with TAM rows, every (segment, cluster, sub-cluster count), outside buckets by volume."""
    tam_segments = sorted({r["segment"] for r in rows if r["in_tam"]})
    clusters = [(items[0]["segment"], name, len({r["subcluster"] for r in items if r["subcluster"]}))
                for name, items in group_by(rows, lambda r: r["cluster"]).items()]
    outside = group_by([r for r in rows if not r["in_tam"]], scope_value)
    buckets = sorted(outside, key=lambda b: -sum(r["sv"] for r in outside[b]))
    return tam_segments, clusters, buckets


def apply_language(cfg: Config) -> None:
    base = base_language(cfg.languages)
    others = [lang["name"] for lang in cfg.languages if lang is not base]
    set_language(f"{others[0]} %" if len(others) == 1 else f"Non-{base['name']} %", base["name"])


def order_sheets(wb: Any, entity_sheets: Sequence[str]) -> None:
    order = HEAD_SHEETS + list(entity_sheets) + TAIL_SHEETS
    by_title = {ws.title: ws for ws in wb._sheets}
    if set(by_title) != set(order) or len(order) != len(by_title):
        raise RuntimeError(f"sheet list drifted: {sorted(set(by_title) ^ set(order))}")
    wb._sheets = [by_title[t] for t in order]


def write_model_sheets(wb: Any, reg: Registry, cfg: Config, rows: List[Row], layout: Layout, ctx: Row) -> None:
    ordered = ctx["ordered"]
    tam_segments, clusters, buckets = model_inputs(rows)
    write_codes(wb, reg, cfg, sorted({r["segment"] for r in rows}), clusters)
    write_assumptions(wb, reg, cfg)
    write_segment_domain(wb, reg, cfg, tam_segments)
    write_competitor_summary(wb, reg, cfg, ctx["etv"])
    write_dashboard(wb, reg, cfg, tam_segments, buckets, date.today().isoformat(), ctx["big_name"])
    write_segmentation(wb, cfg, rows, list(layout.flag_names().items()))
    ctx["stats"]["opportunities"] = write_opportunities(wb, ordered, cfg.client_name)
    ctx["entity_sheets"] = write_entity_sheets(wb, reg, cfg, rows)
    ctx["stats"]["ku_formulas"] = write_keyword_universe(wb, ordered, layout)
    write_rankings(wb, reg, cfg, ctx["rankings"], {r["norm"]: r["sv"] for r in ctx["all_rows"]},
                   {r["norm"]: r["relevance"] for r in ctx["all_rows"]})
    write_gsc(wb, reg, cfg, ctx["gsc_rows"])
    write_methodology(wb, methodology_sections(ctx["stats"], cfg))


def build_market_model(rows: List[Row], cfg: Config, ctx: Row, path: Path) -> Path:
    wb = openpyxl.Workbook(write_only=True)
    ctx["ordered"] = ku_order(rows)
    names = cfg.competitor_names()
    flags = [k for k in rows[0] if k.startswith(FLAG_PREFIX)]
    layout = Layout(names, flags, len(ctx["ordered"]), [(e.header, e.key) for e in cfg.entities],
                    cfg.client_name, cfg.estimate_label)
    reg = Registry(names=layout.names())
    reg.cols.update({f"rank:{n}": layout.rank_name(n) for n in names})
    ctx["stats"]["rank_example"] = layout.rank_name(names[0])
    write_model_sheets(wb, reg, cfg, rows, layout, ctx)
    order_sheets(wb, ctx["entity_sheets"])
    add_names(wb, reg.names)
    wb.calculation.fullCalcOnLoad = True
    wb.save(path)
    return path


# ── entry point ──────────────────────────────────────────────────────────────

def twin_rows(all_rows: List[Row], limit: int) -> List[Row]:
    """Half the rows from the TAM, half from outside, highest volume first."""
    ranked = sorted(all_rows, key=lambda r: -r["sv"])
    half = limit // 2
    return [r for r in ranked if r["in_tam"]][:half] + [r for r in ranked if not r["in_tam"]][:half]


def check_model(rows: Sequence[Row], cfg: Config) -> None:
    if not rows:
        raise SystemExit("model.csv has no rows — run the pipeline first")
    missing = [n for n in cfg.competitor_names() if f"{RANK_PREFIX}{n}" not in rows[0]]
    missing += [e.key for e in cfg.entities if e.key not in rows[0]]
    if missing:
        raise SystemExit(f"model.csv lacks columns for {missing} — re-run tam_model.py with this tam_config.json")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", choices=["model", "clusters", "list"])
    parser.add_argument("--limit", type=int, default=0)
    add_common_args(parser)
    return parser.parse_args()


def build_model_book(rows: List[Row], cfg: Config, paths: Paths, ctx: Row, suffix: str) -> None:
    expected = expected_values(rows, cfg, paths.data)
    etv = domain_etv(cfg, paths)
    ctx.update({"etv": etv,
                "big_name": pick_big_name(etv, expected["domains"], cfg.competitor_names(), cfg.big_name)})
    path = build_market_model(rows, cfg, ctx, paths.output / f"{cfg.client_slug}_Search_Market_Model{suffix}.xlsx")
    log.info("→ %s", path)
    write_expected(paths.data / f"reconcile{suffix}.json", expected)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = parse_args()
    cfg, paths = setup(args)
    all_rows = load_model(paths.data)
    check_model(all_rows, cfg)
    rows = twin_rows(all_rows, args.limit) if args.limit else all_rows
    suffix = f"_TWIN_{args.limit}" if args.limit else ""
    apply_language(cfg)
    try:
        gsc_rows = validate_gsc(read_gsc(cfg))
    except ValueError as exc:
        raise SystemExit(f"{cfg.gsc_file}: {exc}") from exc
    rankings = read_csv(paths.data / "rankings.csv")
    stats = compute_stats(rows, cfg, paths, gsc_rows, rankings)
    paths.output.mkdir(parents=True, exist_ok=True)
    if args.only in (None, "model"):
        ctx: Row = {"stats": stats, "all_rows": all_rows, "gsc_rows": gsc_rows, "rankings": rankings}
        build_model_book(rows, cfg, paths, ctx, suffix)
    if args.only in (None, "clusters"):
        log.info("→ %s", build_clusters(rows, cfg, paths.output / f"{cfg.client_slug}_Keyword_Clusters{suffix}.xlsx"))
    if args.only in (None, "list"):
        out = paths.output / f"{cfg.client_slug}_Keyword_List_SV_KD{suffix}.xlsx"
        log.info("→ %s", build_keyword_list(rows, cfg, stats, out))
    log.info("TAM %s gross / %s dedup · %s kw · client %s/mo · spend $%.2f", f"{stats['tam']:,.0f}",
             f"{stats['tam_dedup']:,.0f}", f"{stats['tam_kw']:,}", f"{stats['client_in_tam']:,.0f}", stats["spend"])


if __name__ == "__main__":
    main()
