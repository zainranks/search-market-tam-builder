"""Compare a recalculated Market Model workbook with the values computed in Python (data/reconcile*.json).

Usage: python3 <skill>/scripts/reconcile.py <model>.xlsx <reconcile>.json
The workbook must hold recalculated values (verify.py recalculates a copy and calls this). Exits 1 on any mismatch.
Every lookup is positional or by a label the build writes, so no client name is needed:
  KPIs       the rows right after the 'Headline' section label, in wb_dashboard.KPI_KEYS order
  scenarios  the three rows after the 'CTR basis' header (default basis first)
  groups     Dashboard rows whose Group cell starts with its Code
  domains    Competitor Summary rows by domain name in column A
  outside    Dashboard rows by bucket name in column A
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import openpyxl

from wb_dashboard import DASHBOARD, HEADLINE, KPI_KEYS, N_SCENARIOS
from wb_market_sheets import CS_SHEET

REL_TOL = 1e-6
ABS_TOL = 0.5                      # clicks / searches: half a unit absorbs float noise in sums of 100k terms
GROUP_METRIC_COLS = {"keywords": 3, "tam": 4, "captured": 8}       # 0-based: Code, Group, Local name, then METRICS
SCENARIO_HEADER = "CTR basis"
SCENARIO_CLICKS_COL = 3
DOMAIN_CLICKS_COL = 7
KPI_VALUE_COL = 1
OUTSIDE_SV_COL = 2
CHECKED_KPIS = ("tam", "dedup", "kw", "captured", "client", "presence", "absent", "ambiguous")
ROW_WIDTH = 16

Result = Tuple[str, Any, float, bool]
SheetRows = List[Tuple[Any, ...]]
log = logging.getLogger("reconcile")


def first_by_label(rows: SheetRows) -> Dict[str, Tuple[Any, ...]]:
    out: Dict[str, Tuple[Any, ...]] = {}
    for row in rows:
        if row and isinstance(row[0], str) and row[0] not in out:
            out[row[0]] = row
    return out


def index_of(rows: SheetRows, label: str) -> Optional[int]:
    return next((i for i, row in enumerate(rows) if row and row[0] == label), None)


def cell(row: Optional[Sequence[Any]], idx: int) -> Any:
    return row[idx] if row is not None and len(row) > idx else None


def row_at(rows: SheetRows, anchor: Optional[int], offset: int) -> Optional[Tuple[Any, ...]]:
    """The row `offset` below the anchor row, or None when the anchor is missing or the sheet is too short."""
    if anchor is None or anchor + offset >= len(rows):
        return None
    return rows[anchor + offset]


def close(a: Any, b: float) -> bool:
    if not isinstance(a, (int, float)) or isinstance(a, bool):
        return False
    tolerance = ABS_TOL if abs(b) >= 1 else REL_TOL      # counts / clicks vs. ratios
    return abs(a - b) <= max(tolerance, REL_TOL * abs(b))


def check(results: List[Result], name: str, got: Any, want: float) -> None:
    results.append((name, got, want, close(got, want)))


def check_kpis(results: List[Result], dash: SheetRows, kpi: Dict[str, float]) -> None:
    start = index_of(dash, HEADLINE)
    for key in CHECKED_KPIS:
        row = row_at(dash, start, 1 + KPI_KEYS.index(key))
        check(results, f"KPI {key}", cell(row, KPI_VALUE_COL), kpi[key])


def check_scenarios(results: List[Result], dash: SheetRows, scenarios: Sequence[float]) -> None:
    head = index_of(dash, SCENARIO_HEADER)
    for i in range(N_SCENARIOS):
        row = row_at(dash, head, 1 + i)
        label = cell(row, 0) or f"basis {i + 1}"
        check(results, f"scenario {label}", cell(row, SCENARIO_CLICKS_COL), scenarios[i])


def check_groups(results: List[Result], dash: SheetRows, groups: Dict[str, Dict[str, float]]) -> None:
    rows = {row[0]: row for row in dash if len(row) > 1 and isinstance(row[0], str) and isinstance(row[1], str)
            and row[1].split(" ", 1)[0] == row[0]}
    for label, values in groups.items():
        code = label.split(" ", 1)[0]
        for metric, idx in GROUP_METRIC_COLS.items():
            check(results, f"group {code} {metric}", cell(rows.get(code), idx), values[metric])


def reconcile(path: Path, expected: Dict[str, Any]) -> List[Result]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        dash = [tuple(r) + (None,) * ROW_WIDTH for r in wb[DASHBOARD].iter_rows(values_only=True)]
        cs = first_by_label([tuple(r) for r in wb[CS_SHEET].iter_rows(values_only=True)])
    finally:
        wb.close()
    results: List[Result] = []
    check_kpis(results, dash, expected["kpi"])
    check_groups(results, dash, expected["groups"])
    check_scenarios(results, dash, expected["scenarios"])
    for name, clicks in expected["domains"].items():
        check(results, f"domain {name}", cell(cs.get(name), DOMAIN_CLICKS_COL), clicks)
    by_label = first_by_label(dash)
    for bucket, sv in expected["outside"].items():
        check(results, f"outside {bucket}", cell(by_label.get(bucket), OUTSIDE_SV_COL), sv)
    return results


def report(results: Sequence[Result]) -> int:
    bad = [r for r in results if not r[3]]
    for name, got, want, ok in results:
        shown = f"{got:,.4f}" if isinstance(got, (int, float)) else got
        log.info("%s %-48s workbook=%-18s python=%s", "✓" if ok else "✗", name, shown, f"{want:,.4f}")
    log.info("%d checks, %d mismatches", len(results), len(bad))
    return len(bad)


def run(path: Path, expected_path: Path) -> int:
    """Returns the number of mismatches (0 = the workbook reconciles)."""
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    return report(reconcile(path, expected))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    sys.exit(1 if run(Path(sys.argv[1]), Path(sys.argv[2])) else 0)


if __name__ == "__main__":
    main()
