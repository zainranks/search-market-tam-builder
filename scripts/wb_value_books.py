"""The two value workbooks next to the Market Model: Keyword Clusters (one tab per cluster, a formula Summary
over the tabs) and the Keyword List (every keyword with volume and difficulty)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import openpyxl

from ctr_curves import basis_names
from tam_config import Config
from wb_common import TOTAL_FILL, Row, SheetWriter, Text, group_by, opt_num, safe_value

SHEET_NAME_MAX = 31
EXCEL_MAX_ROWS = 1_048_576
BAD_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
NUMERIC = {"int": 0, "num1": 1, "usd": 2}
Columns = Sequence[Tuple[str, str, str]]          # (header, model key, format)

CLUSTER_COLUMNS: Columns = [
    ("Keyword", "keyword", "text"), ("Code", "code", "text"), ("Search volume", "sv", "int"), ("KD", "kd", "int"),
    ("CPC (USD)", "cpc", "usd"), ("Intent", "intent", "text"), ("Language", "language", "text"),
    ("Relevance", "relevance", "text"), ("Signal", "signal", "text"), ("In TAM", "in_tam", "text"),
    ("Close variant of", "variant_of", "text"), ("Sub-cluster", "subcluster", "text"), ("Funnel", "funnel", "text"),
    ("Entity", "entity", "text"), ("Gap status", "gap_status", "text"), ("Client position", "client_position", "num1"),
    ("Client clicks / mo", "client_clicks", "num1"), ("Client URL", "client_url", "text"),
    ("Best competitor", "best_competitor", "text"), ("Best competitor rank", "best_competitor_rank", "int"),
    ("Best competitor clicks", "best_competitor_clicks", "num1"), ("Captured clicks", "captured", "num1"),
    ("Not captured", "unclaimed", "num1"), ("Volume source", "sv_source", "text")]
SUMMARY_HEAD = ["Code", "Group", "Segment", "Cluster", "Tab", "Keywords", "Search volume", "Keywords in TAM", "TAM",
                "TAM (dedup)", "Captured", "Capture rate", "Not captured", "Client clicks", "Client % of TAM",
                "Nobody ranking", "Client leads", "Contested / weak", "Not ranking"]
SUMMARY_FMT = ["text"] * 5 + ["int"] * 6 + ["pct", "int", "num1", "pct"] + ["int"] * 4
LIST_COLUMNS: Columns = [
    ("Keyword", "keyword", "text"), ("Code", "code", "text"), ("Group", "group", "text"), ("Normalised", "norm", "text"),
    ("Language", "language", "text"), ("Search volume", "sv", "int"), ("KD", "kd", "int"),
    ("CPC (USD)", "cpc", "usd"), ("Competition", "competition", "text"), ("Intent", "intent", "text"),
    ("Volume source", "sv_source", "text"), ("Sources", "sources", "text"), ("Origin", "origin_type", "text"),
    ("Relevance", "relevance", "text"), ("Signal", "signal", "text"), ("In TAM", "in_tam", "text"),
    ("Close variant of", "variant_of", "text"), ("Segment", "segment", "text"), ("Cluster", "cluster", "text"),
    ("Sub-cluster", "subcluster", "text")]


def cell_value(row: Row, key: str, fmt: str) -> Any:
    value = row.get(key)
    if key == "in_tam":
        return "Yes" if value else "No"
    if fmt in NUMERIC:
        number = opt_num(value)
        return None if number is None else round(number, NUMERIC[fmt])
    return value if value not in ("", None) else None


def write_values_sheet(wb: Any, title: str, rows: Sequence[Row], columns: Columns, widths: Sequence[float]) -> int:
    """Plain rounded values without per-cell formats (styling 100k+ rows is slow and adds nothing)."""
    sw = SheetWriter(wb, title, widths)
    sw.header([c[0] for c in columns])
    for row in sorted(rows, key=lambda r: (-r["sv"], r["keyword"])):
        sw.append([safe_value(sw.ws, cell_value(row, key, fmt)) for _, key, fmt in columns])
    sw.freeze("B2")
    sw.autofilter(1, sw.row, len(columns))
    return sw.row


def tab_name(cluster: str, used: set) -> str:
    base = BAD_SHEET_CHARS.sub("-", cluster).replace("·", "-")
    base = re.sub(r"\s+", " ", base).strip()[:SHEET_NAME_MAX] or "Cluster"
    name, i = base, 2
    while name.lower() in used:
        suffix = f" ({i})"
        name, i = base[:SHEET_NAME_MAX - len(suffix)] + suffix, i + 1
    used.add(name.lower())
    return name


def summary_formulas(tab: str, n: int, r: int) -> List[str]:
    sheet = tab.replace("'", "''")

    def rng(c: str) -> str:
        return f"'{sheet}'!${c}$2:${c}${n + 1}"

    tam = f'{rng("J")},"Yes"'
    status = [f'COUNTIFS({tam},{rng("O")},"{s}")' for s in ("Contested (top 10)", "Ranking weak (11+)")]
    return [f"=COUNTA({rng('A')})", f"=SUM({rng('C')})", f"=COUNTIFS({tam})", f"=SUMIFS({rng('C')},{tam})",
            f'=SUMIFS({rng("C")},{tam},{rng("K")},"")', f"=SUMIFS({rng('V')},{tam})", f"=IFERROR(K{r}/I{r},0)",
            f"=SUMIFS({rng('W')},{tam})", f"=SUMIFS({rng('Q')},{tam})", f"=IFERROR(N{r}/I{r},0)",
            f'=COUNTIFS({tam},{rng("O")},"Nobody ranking (open)")', f'=COUNTIFS({tam},{rng("O")},"Client leads*")',
            "=" + "+".join(status), f'=COUNTIFS({tam},{rng("O")},"Not ranking")']


def write_cluster_summary(wb: Any, cfg: Config, clusters: Dict[str, List[Row]], order: Sequence[str],
                          tabs: Dict[str, str], total_rows: int) -> None:
    sw = SheetWriter(wb, "Summary", [10, 30, 40, 44, 32] + [12] * 14)
    default_basis = basis_names(cfg.data_source, cfg.client_name)[0]
    sw.title("Keyword clusters — every keyword in exactly one cluster",
             f"{total_rows:,} keywords · one tab per cluster, sorted by volume · Summary cells are formulas over the "
             f"tabs · tab values use the default CTR basis ({default_basis})")
    sw.blank()
    sw.header(SUMMARY_HEAD)
    first = sw.row + 1
    for cluster in order:
        items = clusters[cluster]
        r = sw.row + 1
        lead = [Text(items[0]["code"]), Text(items[0]["group"]), Text(items[0]["segment"]), Text(cluster), Text(tabs[cluster])]
        sw.values(lead + summary_formulas(tabs[cluster], len(items), r), SUMMARY_FMT)
    last = sw.row
    total = last + 1
    sums = {c: f"=SUM({c}{first}:{c}{last})" for c in "FGHIJKMNPQRS"}
    sw.values(["Total", "", "", f"{len(order)} clusters", ""] + [sums[c] for c in "FGHIJK"]
              + [f"=IFERROR(K{total}/I{total},0)", sums["M"], sums["N"], f"=IFERROR(N{total}/I{total},0)"]
              + [sums[c] for c in "PQRS"], SUMMARY_FMT, "bold", TOTAL_FILL)
    sw.freeze("E5")
    sw.autofilter(first - 1, last, len(SUMMARY_HEAD))


def build_clusters(rows: List[Row], cfg: Config, path: Path) -> Path:
    wb = openpyxl.Workbook(write_only=True)
    clusters = group_by(rows, lambda r: r["cluster"])
    biggest = max((len(v) for v in clusters.values()), default=0)
    if biggest + 1 > EXCEL_MAX_ROWS:
        raise RuntimeError(f"a cluster has {biggest:,} keywords — more than one sheet can hold; split it in the rules")
    used: set = {"summary"}
    order = sorted(clusters, key=lambda c: (clusters[c][0]["code"].split("-")[0], clusters[c][0]["segment"], c))
    tabs = {c: tab_name(c, used) for c in order}
    write_cluster_summary(wb, cfg, clusters, order, tabs, len(rows))
    for cluster in order:
        write_values_sheet(wb, tabs[cluster], clusters[cluster], CLUSTER_COLUMNS, [40, 10] + [12] * 24)
    wb.calculation.fullCalcOnLoad = True
    wb.save(path)
    return path


def readme_lines(rows: Sequence[Row], cfg: Config, stats: Row) -> List[str]:
    kd = sum(1 for r in rows if r["kd"])
    example = stats.get("code_example") or "group code + cluster code"
    return [
        f"{len(rows):,} unique keywords (exact duplicates removed after normalisation; variants kept).",
        f"Search volume: {cfg.volume_label}, {cfg.country}. KD: {cfg.data_source} keyword difficulty (0–100), "
        f"available for {kd:,} keywords.",
        "Filter 'In TAM' = Yes for the in-scope market; Relevance / Signal / Cluster explain every exclusion.",
        f"Code = group code + cluster code ({example}); Group = the top level (see the Codes sheet of the Market "
        "Model).",
        "Sources: which pull or export (or Search Console) surfaced the keyword; Volume source: whose volume is shown "
        "(the highest-precedence source wins; volumes are not max-merged).",
        f"TAM {stats['tam']:,.0f} gross · {stats['tam_dedup']:,.0f} after close-variant dedup.",
    ]


def build_keyword_list(rows: List[Row], cfg: Config, stats: Row, path: Path) -> Path:
    wb = openpyxl.Workbook(write_only=True)
    sw = SheetWriter(wb, "README", [120])
    sw.title(f"{cfg.client_name} — every unique keyword with search volume and keyword difficulty")
    for line in readme_lines(rows, cfg, stats):
        sw.text(line)
    write_values_sheet(wb, "Keywords", rows, LIST_COLUMNS, [40, 10, 28, 30] + [12] * 20)
    wb.save(path)
    return path
