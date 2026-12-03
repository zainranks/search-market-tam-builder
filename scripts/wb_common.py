"""Shared workbook plumbing for the TAM deliverables: styles, a sequential sheet writer (openpyxl write-only mode —
a universe can be 100k+ rows) and model loading."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

FONT = "Arial"
FMT = {"int": '#,##0;-#,##0;"-"', "pct": '0.0%;-0.0%;"-"', "num1": '#,##0.0;-#,##0.0;"-"',
       "num2": '0.00;-0.00;"-"', "usd": '"$"#,##0.00;-"$"#,##0.00;"-"', "text": "@", "raw": "General"}
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
TOTAL_FILL = PatternFill("solid", fgColor="D9E1F2")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
SECTION_FILL = PatternFill("solid", fgColor="E7E6E6")
FORMULA_FILL = PatternFill("solid", fgColor="375623")     # header of a column whose cells are formulas
STYLE = {
    "title": Font(name=FONT, size=14, bold=True, color="1F3864"),
    "subtitle": Font(name=FONT, size=10, italic=True, color="595959"),
    "section": Font(name=FONT, size=11, bold=True, color="1F3864"),
    "header": Font(name=FONT, size=10, bold=True, color="FFFFFF"),
    "body": Font(name=FONT, size=10),
    "bold": Font(name=FONT, size=10, bold=True),
}
WRAP = Alignment(wrap_text=True, vertical="top")
NUMERIC_MODEL_KEYS = ("sv", "client_clicks", "client_clicks_raw", "competitor_clicks", "captured", "unclaimed",
                      "best_competitor_clicks", "tam_dedup_sv")
NONE_LABEL = "(none)"

Row = Dict[str, Any]


def read_csv(path: Path) -> List[Row]:
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def num(value: Any) -> float:
    try:
        return float(value) if value not in (None, "") else 0.0
    except ValueError:
        return 0.0


def opt_num(value: Any) -> Optional[float]:
    return None if value in (None, "") else num(value)


def is_true(value: Any) -> bool:
    return value in (True, "True", "true", "1", "Yes")


def load_model(data: Path) -> List[Row]:
    path = data / "model.csv"
    if not path.exists():
        raise SystemExit(f"{path} not found — run tam_model.py first")
    rows = read_csv(path)
    for row in rows:
        for key in NUMERIC_MODEL_KEYS:
            row[key] = num(row[key])
        row["in_tam"] = is_true(row["in_tam"])
        row["local_language"] = is_true(row["local_language"])
    return rows


def group_by(rows: Sequence[Row], key: Callable[[Row], Any]) -> Dict[str, List[Row]]:
    groups: Dict[str, List[Row]] = {}
    for row in rows:
        groups.setdefault(key(row) or NONE_LABEL, []).append(row)
    return groups


@dataclass(frozen=True)
class Text:
    """A label that came from data (domain, intent, entity, cluster, config name): always a string cell,
    never a formula, even when it starts with '='. Code-built formulas stay plain strings."""
    value: str


def safe_value(ws: Any, value: Any) -> Any:
    """Raw data never becomes a formula: text that starts with '=' is written as a string cell."""
    if isinstance(value, str) and value.startswith("="):
        cell = WriteOnlyCell(ws, value=value)
        cell.data_type = "s"
        return cell
    return value


# ── writer ───────────────────────────────────────────────────────────────────

class SheetWriter:
    """Appends rows top to bottom and tracks the 1-based row number for formulas."""

    def __init__(self, wb: Any, title: str, widths: Sequence[float]) -> None:
        self.ws = wb.create_sheet(title)
        for i, width in enumerate(widths, start=1):
            self.ws.column_dimensions[get_column_letter(i)].width = width
        self.row = 0

    def cell(self, value: Any, style: str = "body", fmt: str = "raw", fill: Optional[PatternFill] = None,
             wrap: bool = False) -> Any:
        c = WriteOnlyCell(self.ws, value=value)
        c.font = STYLE[style]
        if fmt != "raw":
            c.number_format = FMT[fmt]
        if fill is not None:
            c.fill = fill
        if wrap:
            c.alignment = WRAP
        return c

    def append(self, cells: Sequence[Any]) -> int:
        self.ws.append(list(cells))
        self.row += 1
        return self.row

    def blank(self, n: int = 1) -> None:
        for _ in range(n):
            self.append([])

    def title(self, text: str, subtitle: str = "") -> None:
        self.append([self.cell(text, "title")])
        if subtitle:
            self.append([self.cell(subtitle, "subtitle")])

    def section(self, text: str) -> None:
        self.append([self.cell(text, "section", fill=SECTION_FILL)])

    def header(self, labels: Sequence[str]) -> int:
        """Header labels are never formulas; competitor and client names land here, so all are text."""
        return self.append([self._as_text(self.cell(label, "header", fill=HEADER_FILL, wrap=True))
                            for label in labels])

    def values(self, values: Sequence[Any], fmts: Sequence[str], style: str = "body",
               fill: Optional[PatternFill] = None) -> int:
        return self.append([self._value_cell(v, f, style, fill) for v, f in zip(values, fmts)])

    def _value_cell(self, value: Any, fmt: str, style: str, fill: Optional[PatternFill]) -> Any:
        if isinstance(value, Cell):
            return value
        if isinstance(value, Text):
            return self._as_text(self.cell(value.value, style, fmt, fill))
        return self.cell(value, style, fmt, fill)

    @staticmethod
    def _as_text(c: Any) -> Any:
        if isinstance(c.value, str):
            c.data_type = "s"
        return c

    def text_cell(self, value: str) -> Any:
        """Data text that must never be read as a formula, even when it starts with '='."""
        c = self.cell(value)
        c.data_type = "s"
        return c

    def text(self, text: str, style: str = "body") -> int:
        return self.append([self.cell(text, style, wrap=True)])

    def freeze(self, cell: str) -> None:
        self.ws.freeze_panes = cell

    def autofilter(self, first_row: int, last_row: int, n_cols: int) -> None:
        self.ws.auto_filter.ref = f"A{first_row}:{get_column_letter(n_cols)}{max(last_row, first_row + 1)}"


def col(index: int) -> str:
    """1-based column index → letter."""
    return get_column_letter(index)
