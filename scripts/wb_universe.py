"""Keyword Universe sheet: one row per keyword. Data columns are values; the columns with green headers
(Code, Group, In TAM, clicks, capture, gap status, leader …) are formulas that read the row's own data cells,
the Codes sheet and the CTR table on Assumptions."""
from __future__ import annotations

from typing import Any, List, Sequence

from wb_common import FORMULA_FILL, HEADER_FILL, Row, SheetWriter, opt_num, safe_value
from wb_names import KU_SHEET, RANK_PREFIX, Column, Layout

NUMERIC_KEYS = {"sv", "kd", "cpc", "client_clicks_12m", "client_position", "words"}
# Widths of the head columns up to and including Entity, then of the columns after the entity columns.
WIDTHS_BEFORE_ENTITIES = [11, 28, 40, 12, 11, 15, 8, 26, 24, 14, 11, 40, 36, 30, 9, 13, 22]
WIDTHS_AFTER_ENTITIES = [9, 7, 8, 12, 14, 12, 11, 10, 16, 12, 14, 40]
ENTITY_WIDTH, DEFAULT_WIDTH = 14, 10


def ku_order(rows: Sequence[Row]) -> List[Row]:
    """The universe's row order (volume, then keyword); Opportunities stores row numbers in this order."""
    return sorted(rows, key=lambda r: (-r["sv"], r["keyword"]))


def data_value(row: Row, key: str) -> Any:
    value = row.get(key)
    if key.startswith(RANK_PREFIX):
        number = opt_num(value)
        return None if number is None else int(number)
    if key in NUMERIC_KEYS:
        return opt_num(value)
    return value if value not in ("", None) else None


def header_cells(sw: SheetWriter, columns: Sequence[Column]) -> List[Any]:
    """Green header = formula column, navy = data. Only the click columns carry a number format (speed)."""
    return [sw.cell(c.header, "header", fill=FORMULA_FILL if c.formula else HEADER_FILL, wrap=True) for c in columns]


def widths(layout: Layout) -> List[float]:
    head = WIDTHS_BEFORE_ENTITIES + [ENTITY_WIDTH] * len(layout.entities) + WIDTHS_AFTER_ENTITIES
    return head + [DEFAULT_WIDTH] * (len(layout.columns) - len(head))


def write_keyword_universe(wb: Any, ordered: Sequence[Row], layout: Layout) -> int:
    """Writes the sheet; returns the number of formula cells."""
    sw = SheetWriter(wb, KU_SHEET, widths(layout))
    sw.append(header_cells(sw, layout.columns))
    plan = [(c, layout.template(c) if c.formula else "") for c in layout.columns]
    formulas = 0
    for row in ordered:
        r = sw.row + 1
        cells: List[Any] = []
        for column, template in plan:
            if not template:
                cells.append(safe_value(sw.ws, data_value(row, column.key)))
                continue
            text = template.format(r=r)
            cells.append(sw.cell(text, fmt=column.fmt) if column.fmt != "raw" else text)
            formulas += 1
        sw.append(cells)
    sw.freeze("D2")
    sw.autofilter(1, sw.row, len(layout.columns))
    return formulas
