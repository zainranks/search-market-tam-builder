"""Formula-driven aggregation tables: every number is a SUMIFS / COUNTIFS over the Keyword Universe's named
ranges, so re-tagging a keyword or changing the CTR basis updates every table on recalculation.

The local-language share column is labelled from the config ("Arabic %" when the market has one non-Latin
language) and counts every keyword whose Language is not the base (Latin-script) language.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from wb_common import TOTAL_FILL, SheetWriter, col

Criteria = Tuple[Tuple[str, str], ...]          # (named range, criterion expression); "{r}" → this row
MAX_LITERAL = 250                               # Excel caps a text literal inside a formula at 255 characters
TOP10 = 10
OPEN_STATUS = "Nobody ranking (open)"
LOCAL_METRIC = "Local-language %"               # internal name; the header shows LANGUAGE["label"]
LANGUAGE: Dict[str, str] = {"label": LOCAL_METRIC, "base": "English"}

METRICS: List[Tuple[str, str]] = [
    ("Keywords", "int"), ("TAM", "int"), ("TAM (dedup)", "int"), ("% of TAM", "pct"), (LOCAL_METRIC, "pct"),
    ("Captured clicks", "int"), ("Capture rate", "pct"), ("Not captured", "int"), ("Client clicks", "num1"),
    ("Client % of TAM", "pct"), ("Top-10 presence (% of TAM)", "pct"), ("Nobody ranking (kw)", "int"),
]
SUMMED = {0, 1, 2, 5, 7, 8, 11}                  # metric positions that add up in a total row
WEIGHTED = {4: 1, 10: 1}                         # ratios averaged with TAM as the weight (metric → weight metric)
RATIO_PARTS = {3: (1, None), 6: (5, 1), 9: (8, 1)}  # ratio metric → (numerator, denominator or the table's)


def set_language(label: str, base: str) -> None:
    """Called once per build from the config: header label and the base-language name to exclude."""
    LANGUAGE.update(label=label, base=base)


@dataclass(frozen=True)
class Item:
    lead: Tuple[Any, ...]                       # leading cells: label text or formula ("{r}" → this row)
    criteria: Criteria
    tail: Tuple[Any, ...] = ()                  # trailing cells after the metrics ("{r}" → this row)


def fill_row(cells: Sequence[Any], r: int) -> List[Any]:
    return [c.replace("{r}", str(r)) if isinstance(c, str) else c for c in cells]


def criteria_text(criteria: Criteria, r: int) -> str:
    return ",".join(f"{name},{expr.format(r=r)}" for name, expr in criteria)


def sumifs(target: str, criteria: Criteria, r: int, *extra: str) -> str:
    parts = [criteria_text(criteria, r)] + list(extra)
    body = ",".join(p for p in parts if p)
    return f"SUMIFS({target},{body})" if body else f"SUM({target})"


def countifs(criteria: Criteria, r: int, *extra: str) -> str:
    parts = [criteria_text(criteria, r)] + list(extra)
    body = ",".join(p for p in parts if p)
    return f"COUNTIFS({body})" if body else "COUNTA(KU_KEYWORD)"


def _lit(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


def metric_formulas(criteria: Criteria, r: int, first_metric: int, denominator: str) -> List[str]:
    """The twelve metric cells of one row; first_metric is the 1-based column of 'Keywords'."""
    c = {i: f"{col(first_metric + i)}{r}" for i in range(len(METRICS))}
    not_base = "KU_LANG," + _lit("<>" + LANGUAGE["base"])
    return [
        f"={countifs(criteria, r)}",
        f"={sumifs('KU_SV', criteria, r)}",
        f'={sumifs("KU_SV", criteria, r, "KU_VARIANT," + chr(34) * 2)}',
        f"=IFERROR({c[1]}/{denominator},0)",
        f"=IFERROR({sumifs('KU_SV', criteria, r, not_base)}/{c[1]},0)",
        f"={sumifs('KU_CAPTURED', criteria, r)}",
        f"=IFERROR({c[5]}/{c[1]},0)",
        f"={c[1]}-{c[5]}",
        f"={sumifs('KU_CLIENT', criteria, r)}",
        f"=IFERROR({c[8]}/{c[1]},0)",
        f'=IFERROR({sumifs("KU_SV", criteria, r, "KU_BESTTRACKED," + _lit(f"<={TOP10}"))}/{c[1]},0)',
        f'={countifs(criteria, r, "KU_GAP," + _lit(OPEN_STATUS))}',
    ]


def total_formulas(first: int, last: int, total_row: int, first_metric: int, denominator: str) -> List[str]:
    out: List[str] = []
    for i, _ in enumerate(METRICS):
        letter = col(first_metric + i)
        if i in SUMMED:
            out.append(f"=SUM({letter}{first}:{letter}{last})")
        elif i in WEIGHTED:
            w = col(first_metric + WEIGHTED[i])
            out.append(f"=IFERROR(SUMPRODUCT({letter}{first}:{letter}{last},{w}{first}:{w}{last})/{w}{total_row},0)")
        else:
            num, den = RATIO_PARTS[i]
            top = f"{col(first_metric + num)}{total_row}"
            out.append(f"=IFERROR({top}/{denominator if den is None else col(first_metric + den) + str(total_row)},0)")
    return out


def header_label(metric: str, volume_word: str) -> str:
    return LANGUAGE["label"] if metric == LOCAL_METRIC else metric.replace("TAM", volume_word)


def write_formula_table(sw: SheetWriter, lead_headers: Sequence[str], items: Sequence[Item], denominator: str,
                        volume_word: str = "TAM", tail_headers: Sequence[str] = (),
                        lead_fmts: Optional[Sequence[str]] = None, total_label: str = "Total",
                        total_tail: Sequence[Any] = ()) -> Tuple[int, int, int]:
    """Header, one formula row per item, a total row. Returns (first body row, last body row, total row).
    An empty item list still gets one '(none)' row that matches nothing, so the total stays a valid formula."""
    first_metric = len(lead_headers) + 1
    if not items:
        items = [Item(("(none)",) + ("",) * (len(lead_headers) - 1), (("KU_SV", '"<0"'),),
                      ("",) * len(tail_headers))]
    sw.header(list(lead_headers) + [header_label(m, volume_word) for m, _ in METRICS] + list(tail_headers))
    fmts = (list(lead_fmts or ["text"] * len(lead_headers)) + [f for _, f in METRICS]
            + ["text"] * len(tail_headers))
    first = sw.row + 1
    for item in items:
        r = sw.row + 1
        cells = fill_row(item.lead, r) + metric_formulas(item.criteria, r, first_metric, denominator)
        sw.values(cells + fill_row(item.tail, r), fmts)
    last = max(sw.row, first)
    total_row = last + 1
    tail = fill_row(total_tail, total_row) or [""] * len(tail_headers)
    total = [total_label] + [""] * (len(lead_headers) - 1) + total_formulas(first, last, total_row, first_metric,
                                                                              denominator)
    sw.values(total + tail, fmts, "bold", TOTAL_FILL)
    return first, last, total_row


def metric_col(lead_count: int, name: str) -> str:
    """Column letter of a metric in a table with lead_count leading columns."""
    return col(lead_count + 1 + [m for m, _ in METRICS].index(name))


def concat(*parts: str) -> str:
    """Builds a text formula. Plain strings become quoted literals (split under Excel's 255-char limit);
    strings starting with '§' are expressions."""
    pieces: List[str] = []
    for part in parts:
        if part.startswith("§"):
            pieces.append(part[1:])
            continue
        for i in range(0, len(part), MAX_LITERAL):
            pieces.append('"' + part[i:i + MAX_LITERAL].replace('"', '""') + '"')
    return "=" + "&".join(pieces)


def num_text(expr: str, fmt: str = "#,##0") -> str:
    return f'§TEXT({expr},"{fmt}")'
