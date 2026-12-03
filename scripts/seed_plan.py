"""Seed workbook → query plan for the live (DataForSEO) mode.

The seed sheet is read by header name (tam_config.json → seeds.file / seeds.sheet; .xlsx or .csv). Required
columns: an ID, a segment ('<code> · <name>'), a cluster, the seed keyword, its language (name or code from
market.languages) and the match type (Phrase or Exact). Optional: expansion axis, priority (P0–P3), scope and an
alternative spelling that is run as its own query. Phrase seeds whose words contain a broader phrase seed are
'covered' (the broader root's suggestions already include them); the rest are 'root'; Exact seeds are 'exact'.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

import openpyxl

from tam_config import Config

SEED_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "seed_id": ("ID", "Seed ID"), "segment": ("Side/Segment", "Segment"), "cluster": ("Cluster",),
    "keyword": ("Seed keyword", "Keyword"), "language": ("Language",), "match": ("Match type", "Match"),
    "axis": ("Expansion axis", "Axis"), "priority": ("Priority (P0–P3)", "Priority"),
    "scope": ("Scope (TAM)", "Scope"), "alt": ("Alt spelling (also run)", "Alt spelling"),
}
REQUIRED_SEED_KEYS = ("seed_id", "segment", "cluster", "keyword", "language", "match")
PLAN_FIELDS = ["query_id", "seed_id", "keyword", "language", "match", "axis", "priority",
               "scope", "segment", "cluster", "tokens", "role", "covered_by"]
PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
UNRANKED_PRIORITY = 9
HEAD_AXIS = "Head"
PHRASE = "Phrase"
ALT_SUFFIX = "-alt"
MAX_LISTED_ERRORS = 10

Row = Dict[str, Any]


def clean(text: Any) -> str:
    return " ".join(str(text).lower().split())


def tokens(keyword: str) -> FrozenSet[str]:
    return frozenset(re.findall(r"\w+", keyword))


def read_sheet_rows(path: Path, sheet: str) -> List[Sequence[Any]]:
    """All rows of the seed sheet (first row = header). The workbook is opened read-only, values only."""
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as fh:
            return list(csv.reader(fh))
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            raise SystemExit(f"{path.name}: no sheet {sheet!r} (has {wb.sheetnames}); set seeds.sheet")
        return [tuple(r) for r in wb[sheet].iter_rows(values_only=True)]
    finally:
        wb.close()


def column_index(header: Sequence[Any]) -> Dict[str, Optional[int]]:
    names = [str(h).strip() if h is not None else "" for h in header]
    return {key: next((names.index(a) for a in aliases if a in names), None) for key, aliases in SEED_COLUMNS.items()}


def cell(row: Sequence[Any], idx: Dict[str, Optional[int]], key: str) -> Any:
    i = idx[key]
    return row[i] if i is not None and i < len(row) else None


def language_codes(cfg: Config) -> Dict[str, str]:
    codes = {}
    for lang in cfg.languages:
        codes[lang["name"].lower()] = codes[lang["code"].lower()] = lang["code"]
    return codes


def language_code(value: Any, codes: Dict[str, str]) -> Optional[str]:
    """A language cell → API code: a name or code from market.languages, or one leading a mixed label
    such as 'Arabic + Latin term'."""
    text = str(value or "").strip().lower()
    words = text.split()
    for candidate in (text, text.split("+")[0].strip(), words[0] if words else ""):
        if candidate in codes:
            return codes[candidate]
    return None


def seed_queries(row: Sequence[Any], idx: Dict[str, Optional[int]], code: str) -> List[Row]:
    seed_id = str(cell(row, idx, "seed_id"))
    base = {"seed_id": seed_id, "segment": cell(row, idx, "segment"), "cluster": cell(row, idx, "cluster"),
            "match": cell(row, idx, "match"), "language": code, "axis": cell(row, idx, "axis"),
            "priority": cell(row, idx, "priority"), "scope": cell(row, idx, "scope")}
    out = [{**base, "query_id": seed_id, "keyword": clean(cell(row, idx, "keyword"))}]
    if cell(row, idx, "alt"):
        out.append({**base, "query_id": f"{seed_id}{ALT_SUFFIX}", "keyword": clean(cell(row, idx, "alt"))})
    return out


def load_queries(cfg: Config) -> List[Row]:
    if cfg.seeds_file is None:
        raise SystemExit("seeds.file is not set in tam_config.json — the live mode starts from a seed workbook")
    rows = read_sheet_rows(cfg.seeds_file, cfg.seeds_sheet)
    if not rows:
        raise SystemExit(f"{cfg.seeds_file.name}: the seed sheet is empty")
    idx = column_index(rows[0])
    missing = [SEED_COLUMNS[k][0] for k in REQUIRED_SEED_KEYS if idx[k] is None]
    if missing:
        raise SystemExit(f"{cfg.seeds_file.name}: seed sheet is missing columns {missing}")
    langs, queries, errors = language_codes(cfg), [], []
    for n, row in enumerate(rows[1:], start=2):
        if not cell(row, idx, "keyword"):
            continue
        code = language_code(cell(row, idx, "language"), langs)
        if code is None:
            errors.append(f"row {n}: language {cell(row, idx, 'language')!r} is not in market.languages")
            continue
        queries.extend(seed_queries(row, idx, code))
    if errors:
        raise SystemExit(f"{cfg.seeds_file.name}: {len(errors)} bad row(s)\n  " + "\n  ".join(errors[:MAX_LISTED_ERRORS]))
    return queries


def find_parent(query: Row, phrase_queries: List[Row]) -> Optional[Row]:
    """A broader phrase seed whose words are all inside this one (same language)."""
    mine = tokens(query["keyword"])
    for other in phrase_queries:
        if other is query or other["language"] != query["language"]:
            continue
        theirs = tokens(other["keyword"])
        if theirs < mine or (theirs == mine and other["keyword"] < query["keyword"]):
            return other
    return None


def build_plan(queries: List[Row]) -> List[Row]:
    phrase = [q for q in queries if q["match"] == PHRASE]
    parents = {q["query_id"]: find_parent(q, phrase) for q in phrase}
    plan = []
    for q in queries:
        row = {**q, "tokens": len(tokens(q["keyword"])), "covered_by": ""}
        if q["match"] != PHRASE:
            row["role"] = "exact"
        elif parents[q["query_id"]] is None:
            row["role"] = "root"
        else:
            top = q
            while parents.get(top["query_id"]):
                top = parents[top["query_id"]]
            row["role"], row["covered_by"] = "covered", top["query_id"]
        plan.append(row)
    plan.sort(key=lambda r: (PRIORITY_RANK.get(r["priority"], UNRANKED_PRIORITY), r["axis"] != HEAD_AXIS,
                             r["query_id"]))
    return plan


def write_plan(path: Path, plan: List[Row]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=PLAN_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(plan)
    tmp.replace(path)
