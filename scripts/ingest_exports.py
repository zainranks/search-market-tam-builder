"""File mode: build the keyword universe and rankings from keyword-tool exports (Semrush).

Usage: python3 <skill>/scripts/ingest_exports.py [--exports DIR] [--map FILE=NAME ...] [--project DIR] [--data DIR]
Reads every .xlsx / .csv in inputs/exports/ (untrusted: opened read-only, values only, never executed):
  • Organic Positions exports (Keyword, Position, Search Volume, URL, Traffic, …, Position Type), one per tracked
    domain. The domain comes from the file name (Semrush names them '<domain>-organic.Positions-<db>-…') or from
    --map '<file name>=<tracked name>'.
  • Keyword exports (Keyword, Volume, Keyword Difficulty, CPC, …) from Keyword Magic Tool / Keyword Overview.
Headers are validated. Position-export rows are counted by Position Type and only 'Organic' rows rank; SERP-feature
rows (AI overview, image pack, …) are reported, not ranked. The best row per keyword per domain is kept and
Semrush Traffic becomes etv. Search Console queries are added (no volume) so client clicks always land on a row.
Writes data/universe.csv, data/rankings.csv, data/domain_traffic.json ({target: organic traffic in its export})
and data/ingest_report.json.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

import openpyxl

from tam_config import Config, add_common_args, setup
from textnorm import normalise
from universe_build import Universe, add_gsc, observation, write_universe

EXPORT_SUFFIXES = (".xlsx", ".csv")
POSITIONS_REQUIRED = ("Keyword", "Position", "Search Volume", "URL")
KEYWORDS_REQUIRED = ("Keyword", "Volume")
ALIASES = {"kd": ("Keyword Difficulty", "Keyword Difficulty Index", "KD %", "KD"),
           "cpc": ("CPC", "CPC (USD)"), "competition": ("Competition", "Competitive Density"),
           "intent": ("Keyword Intents", "Intent", "Intents"), "traffic": ("Traffic",),
           "type": ("Position Type",)}
ORGANIC = "Organic"
POSITIONS, KEYWORDS = "Organic Positions export", "Keyword export"
SOURCE = {POSITIONS: "Positions export", KEYWORDS: "Keyword export"}
DOMAIN_BOUNDARY = r"(?:[-_ .]|$)"
TRAFFIC_DECIMALS = 2
log = logging.getLogger("ingest_exports")
Row = Dict[str, Any]


class ExportError(ValueError):
    pass


@dataclass
class FileReport:
    file: str
    kind: str
    domain: str = ""
    rows: int = 0
    by_position_type: Dict[str, int] = field(default_factory=dict)
    skipped: int = 0
    kept: int = 0
    unique_keywords: int = 0
    feature_only: int = 0
    feature_only_sv: int = 0
    reconciliation: str = ""
    traffic: float = 0.0


def number(value: Any) -> Optional[float]:
    """Export cells may hold numbers or text ('1,200', '0.49', '' or 'n/a'); None when not a number."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "").replace(",", "").strip()
    try:
        return float(text) if text else None
    except ValueError:
        return None


def whole(value: Optional[float]) -> Optional[int]:
    return None if value is None else int(round(value))


def read_table(path: Path) -> Tuple[List[str], Iterator[Sequence[Any]]]:
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.reader(fh))
    else:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            rows = [tuple(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
        finally:
            wb.close()
    if not rows:
        raise ExportError(f"{path.name}: empty file")
    return [str(h).strip() if h is not None else "" for h in rows[0]], iter(rows[1:])


def kind_of(path: Path, header: Sequence[str]) -> str:
    if all(c in header for c in POSITIONS_REQUIRED):
        return POSITIONS
    if all(c in header for c in KEYWORDS_REQUIRED):
        return KEYWORDS
    raise ExportError(f"{path.name}: not a Semrush Organic Positions export (needs {list(POSITIONS_REQUIRED)}) "
                      f"nor a keyword export (needs {list(KEYWORDS_REQUIRED)}); header was {list(header)[:12]}")


def columns(header: Sequence[str]) -> Dict[str, Optional[int]]:
    idx = {key: next((header.index(a) for a in names if a in header), None) for key, names in ALIASES.items()}
    for name in ("Keyword", "Position", "Search Volume", "Volume", "URL"):
        idx[name] = header.index(name) if name in header else None
    return idx


def get(row: Sequence[Any], idx: Mapping[str, Optional[int]], key: str) -> Any:
    i = idx.get(key)
    return row[i] if i is not None and i < len(row) else None


def domain_for(path: Path, tracked: List[Row], mapping: Mapping[str, str]) -> Row:
    """Tracked domain of a positions export: --map first, else the longest target the file name starts with."""
    by_name = {d["name"]: d for d in tracked}
    if path.name in mapping:
        if mapping[path.name] not in by_name:
            raise ExportError(f"--map {path.name}={mapping[path.name]}: not a tracked name {sorted(by_name)}")
        return by_name[mapping[path.name]]
    name = path.name.lower()
    name = name[4:] if name.startswith("www.") else name
    hits = [d for d in tracked if re.match(re.escape(d["target"]) + DOMAIN_BOUNDARY, name)]
    if not hits:
        raise ExportError(f"{path.name}: cannot tell which tracked domain this export is for — rename it "
                          f"'<domain>-organic.Positions-….xlsx' or pass --map '{path.name}=<name>'")
    return max(hits, key=lambda d: len(d["target"]))


def metrics(row: Sequence[Any], idx: Mapping[str, Optional[int]], volume_col: str) -> Row:
    intent = get(row, idx, "intent")
    return {"sv": whole(number(get(row, idx, volume_col))), "kd": whole(number(get(row, idx, "kd"))),
            "cpc": number(get(row, idx, "cpc")), "competition": number(get(row, idx, "competition")),
            "intent": str(intent).split(",")[0].strip() if intent else None}


def position_rows(header: List[str], rows: Iterator[Sequence[Any]]) -> Iterator[Row]:
    """Every row of an Organic Positions export, parsed (Position Type defaults to Organic when absent)."""
    idx = columns(header)
    for row in rows:
        keyword = str(get(row, idx, "Keyword") or "").strip()
        yield {"keyword": keyword, "norm": normalise(keyword), "position": whole(number(get(row, idx, "Position"))),
               "type": str(get(row, idx, "type") or ORGANIC).strip(), "url": str(get(row, idx, "URL") or ""),
               "traffic": number(get(row, idx, "traffic")) or 0.0, "metrics": metrics(row, idx, "Search Volume")}


def is_ranked(r: Row) -> bool:
    return bool(r["norm"]) and r["position"] is not None and r["position"] >= 1 and r["type"] == ORGANIC


@dataclass
class Breakdown:
    """Rows are not keywords: export rows = Organic unique + feature-only + duplicate/other rows."""
    rows: int = 0
    by_type: Counter = field(default_factory=Counter)
    organic: Set[str] = field(default_factory=set)
    feature_sv: Dict[str, int] = field(default_factory=dict)

    def add(self, r: Row) -> None:
        self.rows += 1
        self.by_type[r["type"]] += 1
        if is_ranked(r):
            self.organic.add(r["norm"])
        elif r["norm"] and r["type"] != ORGANIC:
            self.feature_sv[r["norm"]] = max(self.feature_sv.get(r["norm"], 0), r["metrics"]["sv"] or 0)

    def feature_only(self) -> Dict[str, int]:
        return {n: sv for n, sv in self.feature_sv.items() if n not in self.organic}

    def line(self) -> str:
        fo = self.feature_only()
        return (f"{self.rows:,} rows = {len(self.organic):,} Organic unique + {len(fo):,} feature-only "
                f"(SV {sum(fo.values()):,}) + {self.rows - len(self.organic) - len(fo):,} duplicate/other rows")


def ingest_positions(path: Path, header: List[str], rows: Iterator[Sequence[Any]], domain: Row,
                     universe: Universe) -> FileReport:
    rep, br = FileReport(path.name, POSITIONS, domain["target"]), Breakdown()
    for r in position_rows(header, rows):
        br.add(r)
        if not is_ranked(r):
            continue
        universe.add(observation(r["keyword"], SOURCE[POSITIONS], **r["metrics"]))
        universe.rank(r["keyword"], domain, r["position"], r["traffic"], r["url"])
        rep.kept, rep.traffic = rep.kept + 1, rep.traffic + r["traffic"]
    fo = br.feature_only()
    rep.rows, rep.skipped, rep.by_position_type = br.rows, br.rows - rep.kept, dict(br.by_type)
    rep.unique_keywords, rep.feature_only, rep.feature_only_sv = len(br.organic), len(fo), sum(fo.values())
    rep.reconciliation = br.line()
    return rep


def ingest_keywords(path: Path, header: List[str], rows: Iterator[Sequence[Any]], universe: Universe) -> FileReport:
    idx, rep, seen = columns(header), FileReport(path.name, KEYWORDS), set()
    for row in rows:
        keyword = get(row, idx, "Keyword")
        rep.rows += 1
        if not keyword:
            rep.skipped += 1
            continue
        universe.add(observation(str(keyword), SOURCE[KEYWORDS], **metrics(row, idx, "Volume")))
        rep.kept += 1
        seen.add(str(keyword).strip().lower())
    rep.unique_keywords = len(seen)
    return rep


def export_files(folder: Path) -> List[Path]:
    if not folder.is_dir():
        raise SystemExit(f"{folder} not found — put the Semrush exports in inputs/exports/ (or pass --exports)")
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in EXPORT_SUFFIXES and not p.name.startswith("~$"))
    if not files:
        raise SystemExit(f"{folder}: no .xlsx or .csv exports")
    return files


def ingest(cfg: Config, folder: Path, mapping: Mapping[str, str]) -> Tuple[Universe, List[FileReport]]:
    universe, reports, errors = Universe(), [], []
    for path in export_files(folder):
        try:
            header, rows = read_table(path)
            kind = kind_of(path, header)
            if kind == POSITIONS:
                reports.append(ingest_positions(path, header, rows, domain_for(path, cfg.tracked(), mapping),
                                                universe))
            else:
                reports.append(ingest_keywords(path, header, rows, universe))
        except ExportError as exc:
            errors.append(str(exc))
    if errors:
        raise SystemExit("export problems:\n  - " + "\n  - ".join(errors))
    add_gsc(universe, cfg)
    return universe, reports


def domain_traffic(reports: List[FileReport]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for rep in reports:
        if rep.kind == POSITIONS:
            out[rep.domain] = round(out.get(rep.domain, 0.0) + rep.traffic, TRAFFIC_DECIMALS)
    return out


def write_reports(cfg: Config, data: Path, reports: List[FileReport], n_rows: int) -> None:
    traffic = domain_traffic(reports)
    missing = [d["name"] for d in cfg.tracked() if d["target"] not in traffic]
    serp_rows = sum(v for r in reports for k, v in r.by_position_type.items() if k != ORGANIC)
    report = {"files": [vars(r) for r in reports], "universe_rows": n_rows, "serp_feature_rows_dropped": serp_rows,
              "domains_without_positions_export": missing}
    (data / "domain_traffic.json").write_text(json.dumps(traffic, ensure_ascii=False, indent=2), encoding="utf-8")
    (data / "ingest_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in reports:
        log.info("%-58s %-24s %-22s rows %6s · kept %6s · unique %6s%s", r.file[:58], r.kind, r.domain or "-",
                 f"{r.rows:,}", f"{r.kept:,}", f"{r.unique_keywords:,}",
                 f" · by type {r.by_position_type}" if r.by_position_type else "")
    for r in reports:
        if r.reconciliation:
            log.info("  %s: %s", r.domain, r.reconciliation)
    log.info("SERP-feature rows reported, not ranked: %s", f"{serp_rows:,}")
    if missing:
        log.warning("no Organic Positions export for: %s — their clicks count as 0", ", ".join(missing))


def parse_map(pairs: Sequence[str]) -> Dict[str, str]:
    out = {}
    for pair in pairs:
        if "=" not in pair:
            raise SystemExit(f"--map {pair!r}: expected '<file name>=<tracked name>'")
        file_name, name = pair.split("=", 1)
        out[file_name.strip()] = name.strip()
    return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser)
    parser.add_argument("--exports", help="folder of exports (default: <project>/inputs/exports)")
    parser.add_argument("--map", action="append", default=[], help="'<file name>=<tracked name>' (repeatable)")
    args = parser.parse_args()
    cfg, paths = setup(args)
    folder = Path(args.exports).resolve() if args.exports else cfg.root / "inputs" / "exports"
    universe, reports = ingest(cfg, folder, parse_map(args.map))
    paths.data.mkdir(parents=True, exist_ok=True)
    rows = write_universe(universe, cfg, paths.data)
    write_reports(cfg, paths.data, reports, len(rows))


if __name__ == "__main__":
    main()
