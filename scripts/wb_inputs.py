"""Input sheets of the Market Model.

Codes        — group → segment → cluster legend; the yellow segment → group cells drive the Group / Code columns
Assumptions  — CTR basis switch, CTR by position band (three curves), ranked TAM demand by band × domain, scenarios
Rankings Data / GSC Data — the raw rows the tool-implied and Search Console CTR curves are computed from
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from openpyxl.worksheet.formula import ArrayFormula

import ctr_curves
from groups import Taxonomy
from tam_config import Config
from wb_common import INPUT_FILL, TOTAL_FILL, Row, SheetWriter, Text, col, safe_value
from wb_names import Registry, quote, sheet_range

CODES, ASSUMPTIONS, RANKINGS, GSC = "Codes", "Assumptions", "Rankings Data", "GSC Data"
CLIENT_GSC = "Search Console"
GSC_REQUIRED = ("Query", "Page", "Clicks", "Impressions", "Position")
POSITIONS = 100
CLUSTER_CODE = re.compile(r"^([A-Z]+)(\d*)")


def _named(reg: Registry, name: str, sheet: str, column: str, first: int, last: int) -> None:
    reg.names[name] = sheet_range(sheet, column, first, last)


def _cell_name(reg: Registry, name: str, sheet: str, address: str) -> None:
    reg.names[name] = f"'{sheet}'!{address}"


def to_int(value: Any) -> int:
    """Search Console exports may format counts as '1,234'."""
    return int(float(str(value).replace(",", "") or 0))


# ── Codes ────────────────────────────────────────────────────────────────────

def write_group_table(sw: SheetWriter, reg: Registry, cfg: Config) -> None:
    sw.section("1 · Groups — the top level. Label = what the Group column of every sheet shows")
    sw.header(["Code", "Group", "Local name", "What it holds", "Segments (default)", "Segments mapped now",
               "Label", "Keywords in TAM", "TAM", "% of TAM", "TAM (dedup)"])
    first = sw.row + 1
    fmts = ["text"] * 5 + ["int", "text", "int", "int", "pct", "int"]
    for g in cfg.groups:
        r = sw.row + 1
        sw.values([Text(g.code), Text(g.name), Text(g.local_name), Text(g.holds), Text(", ".join(g.segments)), f"=COUNTIF(MAP_CODE,A{r})",
                   f'=A{r}&" · "&B{r}', f'=COUNTIFS(KU_INTAM,"Yes",KU_GROUP,G{r})',
                   f'=SUMIFS(KU_SV,KU_INTAM,"Yes",KU_GROUP,G{r})', f"=IFERROR(I{r}/TAM_GROSS,0)",
                   f'=SUMIFS(KU_SV,KU_INTAM,"Yes",KU_GROUP,G{r},KU_VARIANT,"")'], fmts)
        reg.rows[f"group:{g.code}"] = r
    last = sw.row
    sw.values(["Total", "", "", "", "", f"=SUM(F{first}:F{last})", ""]
              + [f"=SUM({c}{first}:{c}{last})" for c in "HI"] + [f"=IFERROR(I{last + 1}/TAM_GROSS,0)",
                                                                 f"=SUM(K{first}:K{last})"],
              fmts, "bold", TOTAL_FILL)
    _named(reg, "GROUP_CODES", CODES, "A", first, last)
    _named(reg, "GROUP_LABELS", CODES, "G", first, last)


def write_segment_map(sw: SheetWriter, reg: Registry, taxonomy: Taxonomy, segments: Sequence[str]) -> None:
    sw.section("2 · Segment → group — edit a yellow code to move a segment to another group")
    sw.header(["Letter", "Segment", "Group code", "Group label", "Keywords", "Search volume", "Keywords in TAM",
               "TAM"])
    first = sw.row + 1
    for seg in segments:
        r = sw.row + 1
        sw.append([sw.cell(seg[:1]), sw.cell(seg), sw.cell(taxonomy.group_of(seg).code, "bold", fill=INPUT_FILL),
                   sw.cell(f'=IFERROR(INDEX(GROUP_LABELS,MATCH(C{r},GROUP_CODES,0)),"?? unknown code")'),
                   sw.cell(f"=COUNTIFS(KU_SEGMENT,B{r})", fmt="int"),
                   sw.cell(f"=SUMIFS(KU_SV,KU_SEGMENT,B{r})", fmt="int"),
                   sw.cell(f'=COUNTIFS(KU_INTAM,"Yes",KU_SEGMENT,B{r})', fmt="int"),
                   sw.cell(f'=SUMIFS(KU_SV,KU_INTAM,"Yes",KU_SEGMENT,B{r})', fmt="int")])
    last = sw.row
    sw.values(["Total", "", "", ""] + [f"=SUM({c}{first}:{c}{last})" for c in "EFGH"],
              ["text"] * 4 + ["int"] * 4, "bold", TOTAL_FILL)
    _named(reg, "MAP_SEG", CODES, "A", first, last)
    _named(reg, "MAP_CODE", CODES, "C", first, last)
    _named(reg, "MAP_LABEL", CODES, "D", first, last)


def cluster_sort_key(cluster: str) -> Tuple[str, int]:
    m = CLUSTER_CODE.match(cluster)
    return (m.group(1), int(m.group(2) or 0)) if m else (cluster, 0)


def write_cluster_codes(sw: SheetWriter, clusters: Sequence[Tuple[str, str, int]]) -> None:
    sw.section("3 · Cluster codes — group code + cluster code")
    sw.header(["Code", "Group", "Segment", "Cluster", "Sub-clusters", "Keywords", "Search volume",
               "Keywords in TAM", "TAM", "TAM (dedup)", "Captured clicks", "Client clicks"])
    first = sw.row + 1
    fmts = ["text"] * 4 + ["int"] * 6 + ["num1", "num1"]
    for seg, cluster, n_sub in sorted(clusters, key=lambda c: cluster_sort_key(c[1])):
        r = sw.row + 1
        tam = f'KU_INTAM,"Yes",KU_CLUSTER,D{r}'
        sw.values([f'=LEFT(B{r},FIND(" ",B{r}&" ")-1)&"-"&LEFT(D{r},FIND(" ",D{r}&" ")-1)',
                   f'=IFERROR(INDEX(MAP_LABEL,MATCH(LEFT(C{r},1),MAP_SEG,0)),"??")', seg, cluster, n_sub,
                   f"=COUNTIFS(KU_CLUSTER,D{r})", f"=SUMIFS(KU_SV,KU_CLUSTER,D{r})", f"=COUNTIFS({tam})",
                   f"=SUMIFS(KU_SV,{tam})", f'=SUMIFS(KU_SV,{tam},KU_VARIANT,"")', f"=SUMIFS(KU_CAPTURED,{tam})",
                   f"=SUMIFS(KU_CLIENT,{tam})"], fmts)
    last = sw.row
    sw.values(["Total", "", "", f"{len(clusters)} clusters"] + [f"=SUM({c}{first}:{c}{last})" for c in "EFGHIJKL"],
              fmts, "bold", TOTAL_FILL)
    sw.autofilter(first - 1, last, 12)


def write_codes(wb: Any, reg: Registry, cfg: Config, segments: Sequence[str],
                clusters: Sequence[Tuple[str, str, int]]) -> None:
    sw = SheetWriter(wb, CODES, [10, 30, 34, 62, 13, 12, 32, 12, 13, 10, 13, 13])
    example = cfg.groups[0].code
    sw.title("Codes — related segments grouped, every cluster coded",
             f"Hierarchy: Group (e.g. {example}) → Segment (A) → Cluster (A4) → Sub-cluster · cluster code = "
             f"{example}-A4 · the Keyword Universe's Group and Code columns are formulas that read table 2")
    sw.blank()
    write_group_table(sw, reg, cfg)
    sw.blank()
    write_segment_map(sw, reg, Taxonomy(cfg.groups), segments)
    sw.blank()
    write_cluster_codes(sw, clusters)
    sw.freeze("C4")


# ── Assumptions ──────────────────────────────────────────────────────────────

def basis_names(cfg: Config) -> Tuple[str, str, str]:
    return ctr_curves.basis_names(cfg.data_source, cfg.client_name)


def write_inputs_block(sw: SheetWriter, reg: Registry, cfg: Config) -> None:
    sw.section("Inputs — the yellow cells drive every formula in this workbook")
    names = basis_names(cfg)
    rows: List[Tuple[str, str, Any, str, str]] = [
        ("GSC_MONTHS", "Search Console export covers (months)", cfg.gsc_months, "int",
         "Client clicks / month = Search Console clicks in the export ÷ this"),
        ("CTR_BASIS", f"CTR basis: 1 = {names[0]} · 2 = {names[1]} · 3 = {names[2].split(' (')[0]}",
         ctr_curves.DEFAULT_BASIS, "int", "Switch it and every click, capture and share in the workbook follows"),
        ("CTR_MIN_SV", f"Minimum search volume for the {names[0]} curve", cfg.min_sv, "int",
         "Low volumes are bucketed by the keyword tool, so their traffic ÷ volume ratio is noise"),
    ]
    for name, label, value, fmt, note in rows:
        r = sw.append([sw.cell(label, "bold"), sw.cell(value, "bold", fmt, INPUT_FILL), sw.cell(note, "subtitle")])
        _cell_name(reg, name, ASSUMPTIONS, f"$B${r}")
    choices = ",".join(quote(n) for n in names)
    r = sw.append([sw.cell("CTR basis in use", "bold"), sw.cell(f"=CHOOSE(CTR_BASIS,{choices})", "bold")])
    _cell_name(reg, "CTR_NAME", ASSUMPTIONS, f"$B${r}")
    terms = list(cfg.brand_terms)
    r = sw.append([sw.cell("Brand terms left out of the Search Console curve", "bold")]
                  + [sw.cell(t, fill=INPUT_FILL) for t in terms])
    reg.names["BRAND_TERMS"] = f"'{ASSUMPTIONS}'!$B${r}:${col(1 + len(terms))}${r}"
    for name, label, formula in (("TAM_GROSS", "TAM, gross (from the Keyword Universe)", '=SUMIFS(KU_SV,KU_INTAM,"Yes")'),
                                 ("UNIVERSE_SV", "Search volume of every keyword in the universe", "=SUM(KU_SV)")):
        r = sw.append([sw.cell(label, "bold"), sw.cell(formula, "bold", "int")])
        _cell_name(reg, name, ASSUMPTIONS, f"$B${r}")


def band_formulas(r: int) -> List[Any]:
    tool = ArrayFormula(f"D{r}", f"=IFERROR(MEDIAN(IF((RK_RANK>=B{r})*(RK_RANK<=C{r})*ISNUMBER(RK_RATIO),"
                                 f"RK_RATIO)),0)")
    half = ctr_curves.HALF_STEP
    window = f'GSC_BRAND,"No",GSC_POS,">="&(B{r}-{half}),GSC_POS,"<"&(C{r}+{half})'
    return [tool, f'=COUNTIFS(RK_RANK,">="&B{r},RK_RANK,"<="&C{r},RK_RATIO,">=0")',
            f"=IFERROR(SUMIFS(GSC_CLICKS,{window})/G{r},0)", f"=SUMIFS(GSC_IMPR,{window})"]


def write_band_table(sw: SheetWriter, reg: Registry, cfg: Config) -> None:
    sw.section("CTR by position band — share of a keyword's searches that click a result at that position")
    names = basis_names(cfg)
    sw.header(["Band", "From", "To", f"{names[0]} (median traffic ÷ volume)", "Ranking rows behind it",
               f"{names[1]} (non-brand)", "Impressions behind it", names[2], "Selected (basis in use)"])
    first = sw.row + 1
    fmts = ["text", "int", "int", "pct", "int", "pct", "int", "pct", "pct"]
    for (lo, hi), bench in zip(ctr_curves.BANDS, cfg.benchmark):
        r = sw.row + 1
        values = [str(lo) if lo == hi else f"{lo}–{hi}", lo, hi] + band_formulas(r)
        cells = [sw.cell(v, fmt=f) for v, f in zip(values, fmts)]
        cells += [sw.cell(bench, fmt="pct", fill=INPUT_FILL), sw.cell(f"=CHOOSE(CTR_BASIS,D{r},F{r},H{r})", "bold",
                                                                     "pct")]
        sw.append(cells)
    last = sw.row
    top = first + ctr_curves.PAGE_ONE - 1
    r = sw.values(["Σ positions 1–10", "", ""] + [f"=SUM({c}{first}:{c}{top})" if c in "DFHI" else "" for c in "DEFGHI"],
                  fmts, "bold", TOTAL_FILL)
    for name, letter in (("BAND_LO", "B"), ("BAND_HI", "C"), ("BAND_DFS", "D"), ("BAND_GSC", "F"),
                         ("BAND_BENCH", "H"), ("BAND_SEL", "I")):
        _named(reg, name, ASSUMPTIONS, letter, first, last)
    for name, letter in (("PAGE1_DFS", "D"), ("PAGE1_GSC", "F"), ("PAGE1_BENCH", "H"), ("PAGE1_SEL", "I")):
        _cell_name(reg, name, ASSUMPTIONS, f"${letter}${r}")
    reg.rows["band_first"], reg.rows["band_last"] = first, last


def write_band_matrix(sw: SheetWriter, reg: Registry, cfg: Config) -> None:
    sw.section("TAM search volume where each domain ranks, by position band (× CTR = that domain's clicks)")
    competitors = cfg.competitor_names()
    heads = [f"{cfg.client_name} ({cfg.data_source}-estimate rows)"] + competitors
    sw.header(["Band"] + heads + ["All tracked domains"])
    first, last_band = reg.rows["band_first"], reg.rows["band_last"]
    m_first = sw.row + 1
    end = col(1 + len(heads))
    for b in range(first, last_band + 1):
        r = sw.row + 1
        band = f'">="&$B${b},{{rng}},"<="&$C${b}'
        client = (f'=SUMIFS(KU_SV,KU_INTAM,"Yes",KU_CSRC,{quote(cfg.estimate_label)},KU_CPOS,'
                  + band.format(rng="KU_CPOS") + ")")
        comps = [f'=SUMIFS(KU_SV,KU_INTAM,"Yes",{n},' + band.format(rng=n) + ")"
                 for n in (reg.cols[f"rank:{c}"] for c in competitors)]
        sw.values([f"=A{b}", client] + comps + [f"=SUM(B{r}:{end}{r})"], ["text"] + ["int"] * (len(heads) + 1))
    m_last = sw.row
    sw.values(["Total"] + [f"=SUM({col(i)}{m_first}:{col(i)}{m_last})" for i in range(2, len(heads) + 3)],
              ["text"] + ["int"] * (len(heads) + 1), "bold", TOTAL_FILL)
    reg.rows["matrix_first"], reg.rows["matrix_last"] = m_first, m_last
    for i, name in enumerate([cfg.client_name] + competitors):
        reg.cols[f"matrix:{name}"] = col(2 + i)
    reg.cols["matrix:all"] = col(2 + len(heads))


def write_scenarios(sw: SheetWriter, reg: Registry, cfg: Config) -> None:
    sw.section("Scenario — what the CTR assumption does to capture (TAM, before the per-keyword cap)")
    sw.header(["CTR basis", "Σ CTR positions 1–10", "Page-1 click pool (TAM × Σ CTR)", "Tracked domains' clicks",
               "Capture rate (% of TAM)", "Share of the page-1 click pool", "Not captured (% of TAM)", "In use"])
    m1, m2, b1, b2 = (reg.rows[k] for k in ("matrix_first", "matrix_last", "band_first", "band_last"))
    all_col = reg.cols["matrix:all"]
    gsc_client = f'SUMIFS(KU_CLIENT,KU_INTAM,"Yes",KU_CSRC,"{CLIENT_GSC}")'
    reg.rows["scenario_first"] = sw.row + 1
    for i, (name, letter, page1) in enumerate(zip(basis_names(cfg), "DFH",
                                                  ("PAGE1_DFS", "PAGE1_GSC", "PAGE1_BENCH")), start=1):
        r = sw.row + 1
        sw.values([name, f"={page1}", f"=TAM_GROSS*B{r}",
                   f"={gsc_client}+SUMPRODUCT(${all_col}${m1}:${all_col}${m2},${letter}${b1}:${letter}${b2})",
                   f"=IFERROR(D{r}/TAM_GROSS,0)", f"=IFERROR(D{r}/C{r},0)", f"=1-E{r}",
                   f'=IF(CTR_BASIS={i},"◀ in use","")'], ["text", "pct", "int", "int", "pct", "pct", "pct", "text"])


def write_expanded_ctr(sw: SheetWriter, reg: Registry) -> None:
    sw.section("CTR for every position 1–100 on the basis in use (the per-keyword formulas look up this table)")
    sw.header(["Position", "CTR"])
    first = sw.row + 1
    for pos in range(1, POSITIONS + 1):
        r = sw.row + 1
        sw.values([pos, f'=SUMIFS(BAND_SEL,BAND_LO,"<="&A{r},BAND_HI,">="&A{r})'], ["int", "pct"])
    _named(reg, "CTR_POS", ASSUMPTIONS, "A", first, sw.row)
    _named(reg, "CTR_SEL", ASSUMPTIONS, "B", first, sw.row)


def write_assumptions(wb: Any, reg: Registry, cfg: Config) -> None:
    sw = SheetWriter(wb, ASSUMPTIONS, [62, 16, 14, 18] + [13] * (len(cfg.competitors) + 1))
    sw.title("Assumptions — how a ranking becomes clicks",
             "Clicks on a keyword = search volume × CTR of the position · the three CTR curves are computed by "
             "formula from the Rankings Data and GSC Data sheets (benchmark is typed) · switch the basis in B6")
    sw.blank()
    write_inputs_block(sw, reg, cfg)
    sw.blank()
    write_band_table(sw, reg, cfg)
    sw.blank()
    write_band_matrix(sw, reg, cfg)
    sw.blank()
    write_scenarios(sw, reg, cfg)
    sw.blank()
    write_expanded_ctr(sw, reg)
    sw.freeze("B4")


# ── raw data sheets ──────────────────────────────────────────────────────────

def write_rankings(wb: Any, reg: Registry, cfg: Config, rankings: Sequence[Row], sv: Mapping[str, float],
                   relevance: Mapping[str, str]) -> None:
    sw = SheetWriter(wb, RANKINGS, [40, 18, 8, 14, 13, 18, 14])
    sw.header(["Keyword", "Domain", "Rank", f"Estimated traffic ({cfg.data_source} etv)", "Search volume",
               "Relevance", "Traffic ÷ volume (curve input)"])
    brands = "".join(f",F{{r}}<>{quote(b)}" for b in ctr_curves.BRAND_RELEVANCE)
    template = f'=IF(AND(E{{r}}>=CTR_MIN_SV,E{{r}}>0{brands}),D{{r}}/E{{r}},"")'
    for row in rankings:
        r = sw.row + 1
        sw.append([safe_value(sw.ws, row["keyword"]), row["domain"], int(row["rank"]), float(row["etv"] or 0),
                   sv.get(row["norm"], 0.0), relevance.get(row["norm"], ""), template.format(r=r)])
    last = max(sw.row, 2)
    _named(reg, "RK_RANK", RANKINGS, "C", 2, last)
    _named(reg, "RK_RATIO", RANKINGS, "G", 2, last)
    sw.freeze("A2")
    sw.autofilter(1, sw.row, 7)


def write_gsc(wb: Any, reg: Registry, cfg: Config, gsc_rows: Sequence[Mapping[str, str]]) -> None:
    sw = SheetWriter(wb, GSC, [40, 50, 9, 12, 9, 12])
    sw.header(["Query", "Page", f"Clicks ({cfg.gsc_months} months)", "Impressions", "Position", "Brand query"])
    for row in gsc_rows:
        r = sw.row + 1
        sw.append([safe_value(sw.ws, row["Query"]), safe_value(sw.ws, row["Page"]), to_int(row["Clicks"]),
                   to_int(row["Impressions"]), float(row["Position"]),
                   f'=IF(SUMPRODUCT(--ISNUMBER(SEARCH(BRAND_TERMS,A{r})))>0,"Yes","No")'])
    last = max(sw.row, 2)
    for name, letter in (("GSC_CLICKS", "C"), ("GSC_IMPR", "D"), ("GSC_POS", "E"), ("GSC_BRAND", "F")):
        _named(reg, name, GSC, letter, 2, last)
    sw.freeze("A2")
    sw.autofilter(1, sw.row, 6)


def validate_gsc(rows: Sequence[Mapping[str, str]]) -> List[Dict[str, str]]:
    """Boundary check on the downloaded export: required columns and numeric fields, or fail with the row."""
    if rows and any(k not in rows[0] for k in GSC_REQUIRED):
        raise ValueError(f"GSC export is missing one of the columns {GSC_REQUIRED}")
    for i, row in enumerate(rows, start=2):
        try:
            to_int(row["Clicks"]), to_int(row["Impressions"]), float(row["Position"])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"GSC export line {i}: non-numeric Clicks / Impressions / Position ({exc})") from exc
    return [dict(r) for r in rows]
