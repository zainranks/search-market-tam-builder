"""Keyword-level market model: TAM scope, client clicks, competitor capture, gap, close-variant dedup.

Usage: python3 <skill>/scripts/tam_model.py [--project DIR] [--data DIR]
Reads  <data>/classified.csv (classify.py), <data>/rankings.csv, the Search Console export named in
       tam_config.json → client_clicks.gsc_file (optional; Query × Page, covering client_clicks.months months)
Writes <data>/model.csv          one row per keyword with every computed column
       <data>/model_domains.csv  keyword × domain captured clicks (for Segment × Domain)
       <data>/ctr_curves.json    CTR by position band (tool-implied, client Search Console, benchmark)
Competitor clicks = SV × CTR(position band) on the default curve (ctr_curves.DEFAULT_BASIS) — the same rule the
workbook's formulas apply, so the two agree until someone changes the CTR basis in the workbook.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Pattern, Sequence, Tuple

import ctr_curves
from groups import Taxonomy, label
from tam_config import CLIENT_POOL, Config, Paths, add_common_args, setup
from textnorm import base_language, fold_pattern, normalise
from variants import mark_close_variants, rules_from_config

RANK_PREFIX = "rank: "
FLAG_PREFIX = "flag: "
IN_SCOPE_RELEVANCE = ("Core", "Adjacent")
TAM_SIGNALS = ("Strong", "Contextual")
TOP3, TOP10 = 3, 10
GSC_COLUMNS = ("Query", "Page", "Clicks", "Impressions", "Position")
IMPRESSION_DECIMALS = 1

VOLUME_BANDS = [(0, "0 / no volume"), (50, "1–50"), (200, "51–200"), (1000, "201–1,000"),
                (5000, "1,001–5,000"), (math.inf, "5,001+")]
KD_BANDS = [(14, "0–14 very easy"), (29, "15–29 easy"), (49, "30–49 possible"), (69, "50–69 hard"),
            (100, "70–100 very hard")]
CPC_BANDS = [(0, "0 / none"), (1, "< $1"), (3, "$1–3"), (10, "$3–10"), (math.inf, "$10+")]
POSITION_BANDS = [(3, "1–3"), (10, "4–10"), (20, "11–20"), (50, "21–50"), (math.inf, "51+")]

Row = Dict[str, Any]
Compiled = List[Tuple[str, Pattern[str]]]
log = logging.getLogger("tam_model")


def read_csv(path: Path) -> List[Row]:
    with path.open(encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def to_float(value: Any) -> Optional[float]:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def to_int(value: Any) -> int:
    """GSC exports may format counts as '1,234'."""
    return int(float(str(value).replace(",", "") or 0))


def band(value: Optional[float], bands: List[Tuple[float, str]], missing: str) -> str:
    if value is None:
        return missing
    return next(name for limit, name in bands if value <= limit)


def compile_pairs(pairs: Iterable[Tuple[str, str]]) -> Compiled:
    return [(name, re.compile(fold_pattern(pattern))) for name, pattern in pairs]


def first_match(norm: str, compiled: Compiled) -> str:
    """Canonical value of the first matching pattern (config order: put longer names first)."""
    return next((name for name, pattern in compiled if pattern.search(norm)), "")


# ── client (Search Console) ──────────────────────────────────────────────────

def read_gsc(cfg: Config) -> List[Row]:
    if cfg.gsc_file is None:
        log.info("no Search Console file configured — client clicks come from its own rankings")
        return []
    rows = read_csv(cfg.gsc_file)
    missing = [c for c in GSC_COLUMNS if rows and c not in rows[0]]
    if missing:
        raise SystemExit(f"{cfg.gsc_file}: missing columns {missing} (need {list(GSC_COLUMNS)})")
    return rows


def load_gsc(gsc_rows: List[Row], months: int) -> Dict[str, Row]:
    """Monthly clicks/impressions per normalised query, impression-weighted position, top page."""
    acc: Dict[str, Row] = {}
    for row in gsc_rows:
        norm = normalise(row["Query"])
        if not norm:
            continue
        clicks, impressions = to_int(row["Clicks"]), to_int(row["Impressions"])
        a = acc.setdefault(norm, {"clicks": 0, "impressions": 0, "pos_x_impr": 0.0, "pages": {}})
        a["clicks"] += clicks
        a["impressions"] += impressions
        a["pos_x_impr"] += float(row["Position"]) * impressions
        a["pages"][row["Page"]] = a["pages"].get(row["Page"], 0) + clicks
    return {norm: {"clicks": a["clicks"] / months, "clicks_12m": a["clicks"], "impressions": a["impressions"] / months,
                   "position": a["pos_x_impr"] / a["impressions"] if a["impressions"] else None,
                   "url": max(a["pages"].items(), key=lambda kv: kv[1])[0]}
            for norm, a in acc.items()}


def load_rankings(path: Path) -> Dict[str, List[Row]]:
    by_norm: Dict[str, List[Row]] = {}
    for row in read_csv(path):
        by_norm.setdefault(row["norm"], []).append(row)
    return by_norm


def client_metrics(norm: str, sv: float, gsc: Dict[str, Row], ranks: List[Row], curve: List[float],
                   cfg: Config) -> Row:
    """Search Console where the query is there; else the client's own rank priced on the CTR curve."""
    if norm in gsc:
        g = gsc[norm]
        return {"client_clicks_12m": g["clicks_12m"], "client_clicks_raw": g["clicks"],
                "client_clicks": min(g["clicks"], sv), "client_impressions": round(g["impressions"], IMPRESSION_DECIMALS),
                "client_position": g["position"], "client_source": "Search Console", "client_url": g["url"]}
    own = next((r for r in ranks if r["target"] == cfg.client_domain), None)
    if own:
        clicks = sv * ctr_curves.ctr(int(own["rank"]), curve)
        return {"client_clicks_12m": None, "client_clicks_raw": clicks, "client_clicks": clicks,
                "client_impressions": None, "client_position": float(own["rank"]),
                "client_source": cfg.estimate_label, "client_url": own["url"]}
    return {"client_clicks_12m": None, "client_clicks_raw": 0.0, "client_clicks": 0.0, "client_impressions": None,
            "client_position": None, "client_source": "", "client_url": ""}


# ── competitors ──────────────────────────────────────────────────────────────

def competitor_metrics(sv: float, ranks: List[Row], curve: List[float], order: List[str],
                       client_domain: str) -> Tuple[Row, List[Row]]:
    """Clicks = SV × CTR(rank band). Best competitor = best rank; ties go to the earlier competitor in the config —
    the workbook's MATCH() over the rank columns breaks ties the same way."""
    rivals = sorted((r for r in ranks if r["target"] != client_domain and r["domain"] in order),
                    key=lambda r: order.index(r["domain"]))
    domain_rows = [{"domain": r["domain"], "pool": r["pool"], "rank": int(r["rank"]),
                    "clicks": sv * ctr_curves.ctr(int(r["rank"]), curve)} for r in rivals]
    best = min(domain_rows, key=lambda d: d["rank"], default=None)
    rank_columns: Row = {f"{RANK_PREFIX}{name}": None for name in order}
    rank_columns.update({f"{RANK_PREFIX}{d['domain']}": d["rank"] for d in domain_rows})
    return {"competitors_ranking": len(domain_rows),
            "competitors_top10": sum(1 for d in domain_rows if d["rank"] <= TOP10),
            "competitor_clicks": sum(d["clicks"] for d in domain_rows),
            "best_competitor": best["domain"] if best else "",
            "best_competitor_pool": best["pool"] if best else "",
            "best_competitor_clicks": best["clicks"] if best else 0.0,
            "best_competitor_rank": best["rank"] if best else None, **rank_columns}, domain_rows


def gap_status(client: Row, comp: Row) -> str:
    position = client["client_position"]
    if position is None:
        return "Not ranking" if comp["competitors_ranking"] else "Nobody ranking (open)"
    if client["client_clicks"] > 0 and client["client_clicks"] >= comp["best_competitor_clicks"]:
        return "Client leads (top 3)" if position <= TOP3 else "Client leads"
    return "Contested (top 10)" if position <= TOP10 else "Ranking weak (11+)"


def leader(client: Row, comp: Row, client_name: str) -> str:
    if client["client_clicks"] > 0 and client["client_clicks"] >= comp["best_competitor_clicks"]:
        return client_name
    return comp["best_competitor"] if comp["best_competitor_clicks"] > 0 else ""


# ── scope, flags ─────────────────────────────────────────────────────────────

def outside_reason(row: Row) -> str:
    """Empty when the keyword counts in the TAM; otherwise the bucket it is reported under."""
    if row["relevance"] in IN_SCOPE_RELEVANCE:
        return "" if row["signal"] in TAM_SIGNALS else f"{row['signal']} ({row['relevance']} if confirmed)"
    return row["relevance"]


def subcluster_of(row: Row) -> str:
    """Every keyword gets exactly one sub-cluster: the rule's split, else the entity (competitor brand), else the
    cluster's catch-all."""
    return row["subcluster"] or row.get("entity", "") or f"{row['cluster'].split(' · ')[0]} · general"


def best_tracked(client: Row, comp: Row) -> Optional[float]:
    positions = [p for p in (client["client_position"], comp["best_competitor_rank"]) if p is not None]
    return min(positions) if positions else None


# ── assemble ─────────────────────────────────────────────────────────────────

class ModelContext:
    """Everything model_row needs, compiled once."""

    def __init__(self, cfg: Config, gsc: Dict[str, Row], rankings: Dict[str, List[Row]], curve: List[float]) -> None:
        self.cfg, self.gsc, self.rankings, self.curve = cfg, gsc, rankings, curve
        self.order = cfg.competitor_names()
        self.taxonomy = Taxonomy(cfg.groups)
        self.flags = compile_pairs(cfg.flags)
        self.entities = [(e.key, compile_pairs(e.values)) for e in cfg.entities]
        self.base_language = base_language(cfg.languages)["name"]

    def tags(self, row: Row) -> Row:
        """Entity columns (e.g. city) right after intent, as in the workbook's Keyword Universe."""
        return {key: first_match(row["norm"], compiled) for key, compiled in self.entities}

    def flag_columns(self, norm: str) -> Row:
        return {f"{FLAG_PREFIX}{name}": "Yes" if pattern.search(norm) else "No" for name, pattern in self.flags}


def model_row(row: Row, ctx: ModelContext) -> Tuple[Row, List[Row]]:
    cfg = ctx.cfg
    sv = to_float(row["sv"]) or 0.0
    ranks = ctx.rankings.get(row["norm"], [])
    client = client_metrics(row["norm"], sv, ctx.gsc, ranks, ctx.curve, cfg)
    comp, domain_rows = competitor_metrics(sv, ranks, ctx.curve, ctx.order, cfg.client_domain)
    captured = min(sv, client["client_clicks"] + comp["competitor_clicks"])
    reason = outside_reason(row)
    group = ctx.taxonomy.group_of(row["segment"])
    out = {**row, "group_code": group.code, "group": label(group),
           "code": ctx.taxonomy.full_code(row["segment"], row["cluster"]),
           "sv": sv, "kd": to_float(row["kd"]), "cpc": to_float(row["cpc"]),
           "in_tam": not reason, "outside_reason": reason, **client, **comp,
           "captured": captured, "unclaimed": sv - captured, "best_tracked_rank": best_tracked(client, comp),
           "gap_status": gap_status(client, comp), "leader": leader(client, comp, cfg.client_name),
           "volume_band": band(sv, VOLUME_BANDS, ""), "kd_band": band(to_float(row["kd"]), KD_BANDS, "n/a"),
           "cpc_band": band(to_float(row["cpc"]) or 0.0, CPC_BANDS, "0 / none"),
           "position_band": band(client["client_position"], POSITION_BANDS, "Not ranking"),
           "intent": row["intent"] or "n/a", **ctx.tags(row), "subcluster": subcluster_of(row),
           "local_language": row["language"] != ctx.base_language, **ctx.flag_columns(row["norm"])}
    domain_rows = [{**d, "norm": row["norm"], "segment": row["segment"], "in_tam": out["in_tam"]}
                   for d in domain_rows]
    if client["client_clicks"] > 0:
        domain_rows.append({"domain": cfg.client_name, "pool": CLIENT_POOL, "rank": client["client_position"],
                            "clicks": client["client_clicks"], "norm": row["norm"], "segment": row["segment"],
                            "in_tam": out["in_tam"]})
    return out, domain_rows


DOMAIN_FIELDS = ["domain", "pool", "rank", "clicks", "norm", "segment", "in_tam"]


def write_csv(path: Path, rows: Iterable[Row], fieldnames: Optional[List[str]] = None) -> None:
    rows = list(rows)
    if not rows and not fieldnames:
        raise SystemExit(f"nothing to write to {path}")
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames or list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)


def load_curve(cfg: Config, paths: Paths, classified: List[Row], gsc_rows: List[Row]) -> List[float]:
    """Builds every CTR basis, saves them for the workbook, returns the default one."""
    sv = {r["norm"]: to_float(r["sv"]) or 0.0 for r in classified}
    relevance = {r["norm"]: r["relevance"] for r in classified}
    names = ctr_curves.basis_names(cfg.data_source, cfg.client_name)
    curves = ctr_curves.build_curves(read_csv(paths.data / "rankings.csv"), sv, relevance, gsc_rows,
                                     cfg.brand_terms, cfg.benchmark, cfg.min_sv, names)
    (paths.data / "ctr_curves.json").write_text(json.dumps(curves, ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("CTR %s: %s", curves["basis_names"][curves["basis"] - 1],
             " ".join(f"{c:.2%}" for c in curves["selected"]))
    return curves["selected"]


def check_rankings(rankings: Dict[str, List[Row]], cfg: Config) -> None:
    known = set(cfg.competitor_names())
    unknown = sorted({r["domain"] for rows in rankings.values() for r in rows
                      if r["target"] != cfg.client_domain and r["domain"] not in known})
    if unknown:
        log.warning("rankings for domains not in tam_config.json competitors are ignored: %s", unknown)


def build_model(cfg: Config, paths: Paths) -> Tuple[List[Row], List[Row]]:
    for name in ("classified.csv", "rankings.csv"):
        if not (paths.data / name).exists():
            raise SystemExit(f"{paths.data / name} not found — run classify.py (and ingest/merge) first")
    classified, gsc_rows = read_csv(paths.data / "classified.csv"), read_gsc(cfg)
    rankings = load_rankings(paths.data / "rankings.csv")
    check_rankings(rankings, cfg)
    ctx = ModelContext(cfg, load_gsc(gsc_rows, cfg.gsc_months), rankings,
                       load_curve(cfg, paths, classified, gsc_rows))
    rows, domains = [], []
    for row in classified:
        out, domain_rows = model_row(row, ctx)
        rows.append(out)
        domains += domain_rows
    mark_close_variants(rows, rules_from_config(cfg))
    return rows, domains


def report(rows: Sequence[Row], domains: Sequence[Row]) -> None:
    tam = [r for r in rows if r["in_tam"]]
    log.info("%s keywords · TAM %s kw / %s SV gross · %s SV after close-variant dedup", f"{len(rows):,}",
             f"{len(tam):,}", f"{sum(r['sv'] for r in tam):,.0f}", f"{sum(r['tam_dedup_sv'] for r in rows):,.0f}")
    log.info("captured %s · client %s · %d domains with clicks", f"{sum(r['captured'] for r in tam):,.0f}",
             f"{sum(r['client_clicks'] for r in tam):,.0f}", len({d['domain'] for d in domains}))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser)
    cfg, paths = setup(parser.parse_args())
    rows, domains = build_model(cfg, paths)
    write_csv(paths.data / "model.csv", rows)
    write_csv(paths.data / "model_domains.csv", domains, DOMAIN_FIELDS)
    report(rows, domains)


if __name__ == "__main__":
    main()
