"""Live mode: pull the keyword universe and the tracked domains' rankings from DataForSEO, within a hard budget.

Usage: python3 <skill>/scripts/dataforseo_fetch.py <stage> [--estimate] [--cap USD] [--sample N] [--count-only]
                                                    [--project DIR] [--data DIR]
Stages, in order (responses are cached in data/raw/, so a rerun resumes without paying twice):
  plan         seed sheet (tam_config.json → seeds) → data/plan.csv: root, covered and exact queries. No calls.
  expand       Labs keyword_suggestions, every page, for every root seed (--sample N: N evenly spaced roots)
  exact        Labs keyword_overview for the exact-match seeds
  ideas        Google Ads keywords_for_keywords, 20 seeds per call, by segment
  volumes      Google Ads search_volume for every seed query
  competitors  Labs ranked_keywords (organic, every page) for the client and each competitor, with each one's
               keyword filter; --count-only makes 1-row calls that read total_count, for a quote
  gsc          Google Ads search_volume for Search Console queries not yet in data/universe.csv (after tam_merge)
  report       spend so far by endpoint and the projected cost to finish the expansion. No calls.
  check        completeness of the ranked_keywords pulls (rows pulled vs total_count per domain). No calls.
--estimate prices a paid stage from the plan, the cache and the ledger: no call, no credentials needed.
The cap is budget.cap_usd in tam_config.json, counted over every past run in data/ledger.csv; --cap only lowers it.
Credentials: DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD in the environment — never in a file, never printed.
"""
from __future__ import annotations

import argparse
import csv
import logging
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import dfs_client as dfs
from seed_plan import build_plan, load_queries, write_plan
from tam_config import Config, add_common_args, setup
from textnorm import language_code_of, normalise
from universe_build import gsc_queries

OVERVIEW_BATCH = 700              # max keywords per keyword_overview call
ADS_IDEAS_BATCH = 20              # max seeds per keywords_for_keywords call
ADS_VOLUME_BATCH = 1000           # max keywords per search_volume call
ADS_MIN_INTERVAL = 5.5            # seconds — Google Ads live endpoints allow 12 requests a minute
ADS_MAX_CHARS = 80
ADS_MAX_WORDS = 10
ADS_BAD_CHARS = re.compile(r"[^\w\s&'.-]")   # Google Ads rejects most symbols, e.g. ? ؟ / ( )
WORKERS = 8                       # the API allows 30 simultaneous calls; stay well under
SHORT_ROOT_TOKENS = 2
GSC_FOLDER = "ads_gsc"
ADS_PRICED_SOURCES = ("Ads seed volume", "Ads ideas", "GSC query volume")
FILE_SEP = "__"
SEGMENT_SEP = " ·"
SEED_STAGES = ("expand", "exact", "ideas", "volumes")
PAID_STAGES = ("expand", "exact", "ideas", "volumes", "competitors", "gsc")
FREE_STAGES = ("plan", "report", "check")
EXIT_INCOMPLETE = 3

Row = Dict[str, Any]
Batch = Tuple[str, str, List[str]]          # label, language code, keywords
log = logging.getLogger("dataforseo_fetch")


@dataclass(frozen=True)
class Run:
    cfg: Config
    data: Path
    prices: dfs.Prices
    cap: float

    @property
    def raw(self) -> Path:
        return self.data / "raw"

    @property
    def ledger(self) -> Path:
        return self.data / "ledger.csv"


@dataclass(frozen=True)
class Estimate:
    calls: int
    cost: float
    note: str = ""
    rows: Optional[int] = None         # rows or keywords expected back; None when unknown before the call


# ── work lists ───────────────────────────────────────────────────────────────

def plan_rows(run: Run) -> List[Row]:
    return build_plan(load_queries(run.cfg))


def evenly_spaced(items: List[Row], count: int) -> List[Row]:
    if count <= 0 or count >= len(items):
        return items
    step = len(items) / count
    return [items[int(i * step)] for i in range(count)]


def ads_keyword(keyword: str) -> Optional[str]:
    """Google Ads-safe form of a keyword, or None when Google Ads would reject it."""
    safe = " ".join(ADS_BAD_CHARS.sub(" ", keyword).split())
    if not safe or len(safe) > ADS_MAX_CHARS or len(safe.split()) > ADS_MAX_WORDS:
        return None
    return safe


def ads_batches(plan: List[Row], size: int, by_segment: bool) -> List[Batch]:
    """(label, language, keywords) batches over every seed query, deduplicated per batch group."""
    groups: Dict[Tuple[str, str], List[str]] = {}
    for row in plan:
        safe = ads_keyword(row["keyword"])
        if safe is None:
            log.warning("  skip (Google Ads limits): %s", row["keyword"])
            continue
        key = (str(row["segment"]).split(SEGMENT_SEP)[0] if by_segment else "all", row["language"])
        bucket = groups.setdefault(key, [])
        if safe not in bucket:
            bucket.append(safe)
    return [(f"{code}_{lang}_{i // size}", lang, words[i:i + size])
            for (code, lang), words in sorted(groups.items()) for i in range(0, len(words), size)]


def overview_batches(plan: List[Row], languages: List[str]) -> List[Batch]:
    exact = [r for r in plan if r["role"] == "exact"]
    out = []
    for lang in languages:
        words = sorted({r["keyword"] for r in exact if r["language"] == lang})
        out += [(f"exact_{lang}_{start}", lang, words[start:start + OVERVIEW_BATCH])
                for start in range(0, len(words), OVERVIEW_BATCH)]
    return out


def priced_norms(run: Run) -> set:
    """Keywords that already have a volume or were already sent to Google Ads (merged or still only cached)."""
    universe = run.data / "universe.csv"
    if not universe.exists():
        raise SystemExit(f"{universe} not found — run tam_merge.py before the gsc stage")
    with universe.open(encoding="utf-8") as fh:
        known = {row["norm"] for row in csv.DictReader(fh)
                 if row["sv"] or any(s in row["sources"] for s in ADS_PRICED_SOURCES)}
    for path in (run.raw / GSC_FOLDER).glob("*.json"):
        known.update(normalise(k) for k in dfs.load_json(path).get("seeds") or [])
    return known


def gsc_batches(run: Run) -> List[Batch]:
    """Search Console queries with no volume that Google Ads has not priced yet, Ads-safe, by language.
    New batches are numbered after the cached ones, so a cached file never stands in for different keywords."""
    known = priced_norms(run)
    groups: Dict[str, List[str]] = {lang["code"]: [] for lang in run.cfg.languages}
    seen: set = set()
    for query in gsc_queries(run.cfg):
        safe = ads_keyword(query)
        if safe is None or normalise(query) in known or safe in seen:
            continue
        seen.add(safe)
        groups[language_code_of(safe, run.cfg.languages)].append(safe)
    batches = []
    for lang, words in groups.items():
        start = len(list((run.raw / GSC_FOLDER).glob(f"gsc_{lang}_*.json")))
        batches += [(f"gsc_{lang}_{start + i // ADS_VOLUME_BATCH}", lang, words[i:i + ADS_VOLUME_BATCH])
                    for i in range(0, len(words), ADS_VOLUME_BATCH)]
    return batches


# ── completeness (cached ranked_keywords pages) ──────────────────────────────

def ranked_pages(raw: Path, target: str, folder: str = "ranked") -> List[Tuple[int, Row]]:
    pages = []
    for path in (raw / folder).glob(f"{target}{FILE_SEP}*.json"):
        offset = path.stem.rsplit(FILE_SEP, 1)[-1]
        if path.stem[:-len(offset) - len(FILE_SEP)] == target and offset.isdigit():
            pages.append((int(offset), dfs.load_json(path)))
    return sorted(pages, key=lambda p: p[0])


def completeness(raw: Path, tracked: List[Row]) -> List[Row]:
    """Rows pulled vs DataForSEO's total_count per tracked domain: was any pull cut short?"""
    out = []
    for d in tracked:
        pages = ranked_pages(raw, d["target"])
        pulled = sum(len(p.get("items") or []) for _, p in pages)
        total = pages[0][1].get("total_count") if pages else None
        if not pages:
            status = "not pulled"
        elif total is None and pulled == 0:
            status = "no data (DataForSEO has no rankings for this target — check the domain)"
        elif total is not None and pulled >= total:
            status = "complete" if pulled == total else f"complete (+{pulled - total}: total moved between pages)"
        else:
            status = "INCOMPLETE"
        out.append({"name": d["name"], "target": d["target"], "pulled": pulled, "total": total,
                    "filter": d.get("filter") or "", "status": status})
    return out


def log_completeness(rows: List[Row]) -> int:
    log.info("%-22s %-30s %9s %9s  %s", "Domain", "Target", "pulled", "total", "status")
    for r in rows:
        total = "-" if r["total"] is None else f"{r['total']:,}"
        log.info("%-22s %-30s %9s %9s  %s%s", r["name"][:22], r["target"][:30], f"{r['pulled']:,}", total,
                 r["status"], f"  (filter {r['filter'][:40]})" if r["filter"] else "")
    return sum(1 for r in rows if r["status"] == "INCOMPLETE")


# ── estimates (no calls) ─────────────────────────────────────────────────────

def root_costs(ledger: List[Row]) -> Dict[str, float]:
    costs: Dict[str, float] = {}
    for row in ledger:
        if row["endpoint"].startswith("keyword_suggestions"):
            costs[row["query_id"]] = costs.get(row["query_id"], 0.0) + float(row["cost"] or 0)
    return costs


def estimate_expand(run: Run, todo: List[Row]) -> Estimate:
    done = root_costs(dfs.read_ledger(run.ledger))
    pending = [r for r in todo if not (run.raw / "suggestions" / f"{r['query_id']}{FILE_SEP}p0.json").exists()]
    pending_ids, projected = {r["query_id"] for r in pending}, 0.0
    for short in (True, False):
        members = [r["query_id"] for r in todo if (int(r["tokens"]) <= SHORT_ROOT_TOKENS) == short]
        sampled = [done[q] for q in members if q in done]
        avg = sum(sampled) / len(sampled) if sampled else run.prices.labs_worst
        projected += sum(1 for q in members if q in pending_ids) * avg
    return Estimate(len(pending), projected, f"{len(pending)} of {len(todo)} roots to fetch · minimum "
                    f"${len(pending) * run.prices.labs_call:.2f} · first-page ceiling "
                    f"${len(pending) * run.prices.labs_worst:.2f} (more pages cost more)")


def estimate_batches(run: Run, folder: str, batches: List[Batch], per_call: Optional[float]) -> Estimate:
    todo = [b for b in batches if not (run.raw / folder / f"{b[0]}.json").exists()]
    cost = sum(per_call if per_call is not None else run.prices.labs_call + len(b[2]) * run.prices.labs_row
               for b in todo)
    sent = sum(len(b[2]) for b in todo)
    return Estimate(len(todo), cost, f"{len(todo)} of {len(batches)} batches not cached · {sent:,} keywords sent",
                    sent)


def estimate_competitors(run: Run, count_only: bool) -> Estimate:
    tracked, p = run.cfg.tracked(), run.prices
    if count_only:
        todo = [d for d in tracked if not ranked_pages(run.raw, d["target"], "ranked_count")]
        return Estimate(len(todo), len(todo) * (p.labs_call + p.labs_row), f"{len(todo)} total_count calls", len(todo))
    calls, cost, unknown, expected = 0, 0.0, [], 0
    for d in tracked:
        counted = ranked_pages(run.raw, d["target"], "ranked_count")
        if not counted:
            unknown.append(d["target"])
            continue
        total = counted[0][1].get("total_count") or 0
        cached = {offset for offset, _ in ranked_pages(run.raw, d["target"])}
        offsets = [o for o in range(0, max(total, 1), dfs.PAGE_LIMIT) if o not in cached]
        rows = sum(min(dfs.PAGE_LIMIT, total - o) for o in offsets)
        calls, cost = calls + len(offsets), cost + len(offsets) * p.labs_call + max(rows, 0) * p.labs_row
        expected += max(rows, 0)
        log.info("  %-30s %9s keywords · %3d pages to fetch · ≈ $%.2f", d["target"], f"{total:,}", len(offsets),
                 len(offsets) * p.labs_call + max(rows, 0) * p.labs_row)
    note = f"no total_count yet for {unknown} — run competitors --count-only first" if unknown else ""
    return Estimate(calls, cost, note, expected)


def seed_estimates(run: Run) -> List[Tuple[str, Estimate]]:
    if run.cfg.seeds_file is None:
        return [(s, Estimate(0, 0.0, "no seeds.file in tam_config.json — stage skipped")) for s in SEED_STAGES]
    plan, ads = plan_rows(run), run.prices.ads_call
    codes = [lang["code"] for lang in run.cfg.languages]
    return [("expand", estimate_expand(run, [r for r in plan if r["role"] == "root"])),
            ("exact", estimate_batches(run, "overview", overview_batches(plan, codes), None)),
            ("ideas", estimate_batches(run, "ads_ideas", ads_batches(plan, ADS_IDEAS_BATCH, True), ads)),
            ("volumes", estimate_batches(run, "ads_volume", ads_batches(plan, ADS_VOLUME_BATCH, False), ads))]


def all_estimates(run: Run) -> List[Tuple[str, Estimate]]:
    out = seed_estimates(run) + [("competitors --count-only", estimate_competitors(run, True)),
                                 ("competitors", estimate_competitors(run, False))]
    if run.cfg.gsc_file is None:
        out.append(("gsc", Estimate(0, 0.0, "no Search Console file — stage skipped")))
    elif not (run.data / "universe.csv").exists():
        out.append(("gsc", Estimate(0, 0.0, "priced after tam_merge.py (needs universe.csv)")))
    else:
        out.append(("gsc", estimate_batches(run, GSC_FOLDER, gsc_batches(run), run.prices.ads_call)))
    return out


def stage_estimate_all(run: Run, _args: argparse.Namespace) -> int:
    """Quote for every paid stage: calls, rows expected, cost, and the total against the cap. No calls."""
    items = all_estimates(run)
    log.info("%-26s %7s %12s %10s  %s", "stage", "calls", "rows", "cost", "note")
    for stage, est in items:
        rows = "unknown" if est.rows is None else f"{est.rows:,}"
        log.info("%-26s %7d %12s %10s  %s", stage, est.calls, rows, f"${est.cost:.2f}", est.note)
    log_estimate(run, "all stages", Estimate(sum(e.calls for _, e in items), sum(e.cost for _, e in items)))
    return 0


def log_estimate(run: Run, stage: str, est: Estimate) -> None:
    spent = dfs.spent(run.ledger)
    left = max(0.0, run.cap - spent)
    log.info("estimate %s: %d call(s) ≈ $%.2f%s", stage, est.calls, est.cost, f" · {est.note}" if est.note else "")
    log.info("budget: spent $%.2f of cap $%.2f · $%.2f left → %s", spent, run.cap, left,
             "fits" if est.cost <= left else "EXCEEDS the cap — the run will stop when the cap is reached")


# ── paid calls ───────────────────────────────────────────────────────────────

def open_session(run: Run) -> dfs.Session:
    if run.cfg.location_code is None:
        raise SystemExit("market.location_code is not set in tam_config.json (DataForSEO location code)")
    return dfs.Session(auth=dfs.auth_header(), budget=dfs.Budget(run.cap, run.ledger), prices=run.prices)


def fetch_root(run: Run, session: dfs.Session, root: Row) -> str:
    """Every page of keyword_suggestions for one root seed; cached pages are reused."""
    token, page = None, 0
    while True:
        path = run.raw / "suggestions" / f"{root['query_id']}{FILE_SEP}p{page}.json"
        if path.exists():
            result = dfs.load_json(path)
        else:
            task = ({"offset_token": token, "limit": dfs.PAGE_LIMIT} if token else
                    {"keyword": root["keyword"], "location_code": run.cfg.location_code,
                     "language_code": root["language"], "limit": dfs.PAGE_LIMIT,
                     "include_seed_keyword": True, "tag": root["query_id"]})
            status, task_out = dfs.paid_call(session, dfs.LABS + "keyword_suggestions/live", task,
                                             root["query_id"], page, run.prices.labs_worst)
            if task_out is None:
                return status
            result = dfs.first_result(task_out)
            dfs.save_json(path, result)
        token, page = result.get("offset_token"), page + 1
        if not token or (result.get("items_count") or 0) < dfs.PAGE_LIMIT:
            return "done"


def run_overview(run: Run, session: dfs.Session, batches: List[Batch]) -> None:
    for label, lang, words in batches:
        path = run.raw / "overview" / f"{label}.json"
        if path.exists():
            continue
        task = {"keywords": words, "location_code": run.cfg.location_code, "language_code": lang}
        status, task_out = dfs.paid_call(session, dfs.LABS + "keyword_overview/live", task, label, 0,
                                         run.prices.labs_worst)
        if task_out is None:
            raise SystemExit(f"stopped on {label}: {status} · spent ${session.budget.spent:.2f}")
        dfs.save_json(path, dfs.first_result(task_out))


def run_ads(run: Run, session: dfs.Session, endpoint: str, folder: str, batches: List[Batch]) -> None:
    """Sequential Google Ads calls at ≤ 12 a minute; cached batches are skipped."""
    last = 0.0
    for label, lang, words in batches:
        path = run.raw / folder / f"{label}.json"
        if path.exists():
            continue
        time.sleep(max(0.0, ADS_MIN_INTERVAL - (time.monotonic() - last)))
        last = time.monotonic()
        task = {"keywords": words, "location_code": run.cfg.location_code, "language_code": lang, "tag": label}
        status, task_out = dfs.paid_call(session, dfs.ADS + endpoint, task, label, 0, run.prices.ads_call)
        if status == "capped":
            raise SystemExit(f"cap reached before {label} · spent ${session.budget.spent:.2f}")
        if task_out is not None:
            dfs.save_json(path, {"seeds": words, "language": lang, "result": task_out.get("result") or []})


def ranked_task(run: Run, domain: Row, offset: int, limit: int) -> Row:
    task: Row = {"target": domain["target"], "location_code": run.cfg.location_code, "item_types": ["organic"],
                 "limit": limit, "offset": offset, "tag": domain["target"]}
    if domain.get("filter"):
        task["filters"] = ["keyword_data.keyword", "regex", domain["filter"]]
    return task


def fetch_domain(run: Run, session: dfs.Session, domain: Row, count_only: bool) -> str:
    """Every organic ranking of one domain in the market (all languages), paged by offset."""
    folder, limit, offset = ("ranked_count", 1, 0) if count_only else ("ranked", dfs.PAGE_LIMIT, 0)
    while True:
        path = run.raw / folder / f"{domain['target']}{FILE_SEP}{offset}.json"
        if path.exists():
            result = dfs.load_json(path)
        else:
            status, task_out = dfs.paid_call(session, dfs.LABS + "ranked_keywords/live",
                                             ranked_task(run, domain, offset, limit), domain["target"], offset,
                                             run.prices.labs_call + limit * run.prices.labs_row)
            if task_out is None:
                return status
            result = dfs.first_result(task_out)
            dfs.save_json(path, result)
        offset += limit
        if count_only or (result.get("items_count") or 0) < limit or offset >= (result.get("total_count") or 0):
            return "done"


def parallel(items: List[Row], work: Any) -> Dict[str, int]:
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        outcomes = list(pool.map(work, items))
    return {k: outcomes.count(k) for k in sorted(set(outcomes))}


# ── stages ───────────────────────────────────────────────────────────────────

def stage_plan(run: Run, _args: argparse.Namespace) -> int:
    plan = plan_rows(run)
    write_plan(run.data / "plan.csv", plan)
    roles = {role: sum(1 for r in plan if r["role"] == role) for role in ("root", "covered", "exact")}
    log.info("queries %d · roots %d · covered %d · exact %d → %s", len(plan), roles["root"], roles["covered"],
             roles["exact"], run.data / "plan.csv")
    log.info("root calls minimum $%.2f · first-page ceiling $%.2f", roles["root"] * run.prices.labs_call,
             roles["root"] * run.prices.labs_worst)
    return 0


def stage_expand(run: Run, args: argparse.Namespace) -> int:
    roots = [r for r in plan_rows(run) if r["role"] == "root"]
    todo = evenly_spaced(roots, args.sample)
    log_estimate(run, "expand", estimate_expand(run, todo))
    if args.estimate:
        return 0
    session = open_session(run)
    counts = parallel(todo, lambda r: fetch_root(run, session, r))
    log.info("outcomes %s · spent now $%.2f", counts, session.budget.spent)
    return 0


def stage_exact(run: Run, args: argparse.Namespace) -> int:
    batches = overview_batches(plan_rows(run), [lang["code"] for lang in run.cfg.languages])
    log_estimate(run, "exact", estimate_batches(run, "overview", batches, None))
    if not args.estimate:
        session = open_session(run)
        run_overview(run, session, batches)
        log.info("exact seeds done · spent now $%.2f", session.budget.spent)
    return 0


def stage_ads(run: Run, args: argparse.Namespace) -> int:
    if args.stage == "gsc":
        endpoint, folder, batches = "search_volume/live", GSC_FOLDER, gsc_batches(run)
    elif args.stage == "ideas":
        endpoint, folder, batches = "keywords_for_keywords/live", "ads_ideas", ads_batches(
            plan_rows(run), ADS_IDEAS_BATCH, True)
    else:
        endpoint, folder, batches = "search_volume/live", "ads_volume", ads_batches(
            plan_rows(run), ADS_VOLUME_BATCH, False)
    log_estimate(run, args.stage, estimate_batches(run, folder, batches, run.prices.ads_call))
    if not args.estimate:
        session = open_session(run)
        run_ads(run, session, endpoint, folder, batches)
        log.info("%s done · spent now $%.2f", args.stage, session.budget.spent)
    return 0


def stage_competitors(run: Run, args: argparse.Namespace) -> int:
    log_estimate(run, "competitors", estimate_competitors(run, args.count_only))
    if args.estimate:
        return 0
    session = open_session(run)
    counts = parallel(run.cfg.tracked(), lambda d: fetch_domain(run, session, d, args.count_only))
    log.info("outcomes %s · spent now $%.2f", counts, session.budget.spent)
    if args.count_only:
        log_estimate(run, "competitors (full pull)", estimate_competitors(run, False))
        return 0
    return EXIT_INCOMPLETE if log_completeness(completeness(run.raw, run.cfg.tracked())) else 0


def stage_report(run: Run, _args: argparse.Namespace) -> int:
    ledger = dfs.read_ledger(run.ledger)
    log.info("spent $%.2f of cap $%.2f · %d calls · %s rows", sum(float(r["cost"] or 0) for r in ledger), run.cap,
             len(ledger), f"{sum(int(r['rows'] or 0) for r in ledger):,}")
    for endpoint in sorted({r["endpoint"] for r in ledger}):
        part = [r for r in ledger if r["endpoint"] == endpoint]
        log.info("  %s: %d calls · $%.2f · %s rows · errors %d", endpoint, len(part),
                 sum(float(r["cost"] or 0) for r in part), f"{sum(int(r['rows'] or 0) for r in part):,}",
                 sum(r["status"] != "ok" for r in part))
    if run.cfg.seeds_file is not None:
        roots = [r for r in plan_rows(run) if r["role"] == "root"]
        log_estimate(run, "expand (remaining)", estimate_expand(run, roots))
    return 0


def stage_check(run: Run, _args: argparse.Namespace) -> int:
    if not (run.raw / "ranked").exists():
        log.info("no %s — nothing pulled from DataForSEO yet (file mode: see data/ingest_report.json)",
                 run.raw / "ranked")
        return 0
    incomplete = log_completeness(completeness(run.raw, run.cfg.tracked()))
    log.info("%s", f"{incomplete} incomplete pull(s) — rerun the competitors stage" if incomplete
             else "every pulled domain is complete")
    return EXIT_INCOMPLETE if incomplete else 0


STAGES = {"plan": stage_plan, "expand": stage_expand, "exact": stage_exact, "ideas": stage_ads,
          "volumes": stage_ads, "gsc": stage_ads, "competitors": stage_competitors, "report": stage_report,
          "check": stage_check}


def effective_cap(cfg: Config, asked: Optional[float]) -> float:
    if asked is not None and asked > cfg.budget_cap:
        raise SystemExit(f"--cap ${asked:.2f} is above budget.cap_usd ${cfg.budget_cap:.2f}; raise the cap in "
                         "tam_config.json only with the client's approval")
    return cfg.budget_cap if asked is None else asked


def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser)
    parser.add_argument("stage", nargs="?", choices=list(FREE_STAGES) + list(PAID_STAGES),
                        help="omit with --estimate for a quote of every paid stage")
    parser.add_argument("--estimate", action="store_true", help="price the stage; makes no API call")
    parser.add_argument("--cap", type=float, help="lower the USD cap for this run (never above budget.cap_usd)")
    parser.add_argument("--sample", type=int, default=0, help="expand: only N evenly spaced roots")
    parser.add_argument("--count-only", action="store_true", help="competitors: 1-row calls to read total_count")
    return parser.parse_args(argv)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = parse_args(sys.argv[1:])
    cfg, paths = setup(args)
    run = Run(cfg, paths.data, dfs.prices_from(cfg.raw), effective_cap(cfg, args.cap))
    if args.stage is None:
        if not args.estimate:
            raise SystemExit("give a stage, or --estimate alone for a quote of every paid stage")
        sys.exit(stage_estimate_all(run, args))
    if args.stage in PAID_STAGES and not args.estimate and run.cap <= 0:
        raise SystemExit("budget.cap_usd is 0 in tam_config.json — set an approved cap before any paid stage")
    sys.exit(STAGES[args.stage](run, args))


if __name__ == "__main__":
    main()
