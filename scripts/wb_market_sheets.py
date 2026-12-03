"""Market Model sheets driven by formulas over the Keyword Universe: Segment × Domain, Competitor Summary,
Opportunities. A domain's clicks = Σ over its ranked TAM keywords of search volume × CTR(position band)."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from tam_config import Config
from wb_common import INPUT_FILL, TOTAL_FILL, Row, SheetWriter, Text, col, opt_num
from wb_inputs import ASSUMPTIONS, CODES
from wb_names import Registry, quote

SD_SHEET = "Segment × Domain"
CS_SHEET = "Competitor Summary"
OPP_SHEET = "Opportunities"
TOP3, TOP10 = 3, 10
CLIENT_LEAD_WEAKNESS_FACTOR = 0.3
UNKNOWN_KD_EASE = 0.5           # neutral ease where the keyword tool has no keyword difficulty
WEIGHTS = [("Volume index", 0.30), ("Not-captured share", 0.20), ("Competitor weakness", 0.20),
           ("Ease (1 − KD/100)", 0.15), ("Intent weight", 0.15)]
INTENT_WEIGHTS = [("transactional", 1.0), ("commercial", 1.0), ("navigational", 0.3), ("informational", 0.4),
                  ("n/a", 0.5)]
KD_MAX = 100


def banded_clicks(rank_range: str, criteria: str) -> str:
    """Σ over position bands of (TAM volume where the domain ranks in the band) × CTR of the band."""
    crit = f"{criteria}," if criteria else ""
    return f'SUMPRODUCT(SUMIFS(KU_SV,{crit}{rank_range},">="&BAND_LO,{rank_range},"<="&BAND_HI),BAND_SEL)'


# ── Segment × Domain ─────────────────────────────────────────────────────────

def best_placed(r: int, hdr: int, c_first: str, c_last: str) -> str:
    span = f"{c_first}{r}:{c_last}{r}"
    return f'=IF(MAX({span})<=0,"",INDEX(${c_first}${hdr}:${c_last}${hdr},MATCH(MAX({span}),{span},0)))'


def sd_block(sw: SheetWriter, reg: Registry, key: str, labels: Sequence[Tuple[str, Any]], cfg: Config,
             tag: str) -> Tuple[int, int]:
    """label | TAM | client | competitors … | All tracked | Best-placed competitor; returns body rows."""
    competitors = cfg.competitor_names()
    n = len(competitors)
    c_first, c_last, all_col = col(4), col(3 + n), col(4 + n)
    hdr = sw.header([tag.title(), "TAM", cfg.client_name] + competitors + ["All tracked domains",
                                                                           "Best-placed competitor"])
    fmts = ["text", "int", "num1"] + ["num1"] * n + ["num1", "text"]
    first = sw.row + 1
    for name, label_cell in labels:
        r = sw.row + 1
        crit = f'KU_INTAM,"Yes",{key},$A{r}'
        comps = [f"={banded_clicks(reg.cols[f'rank:{c}'], crit)}" for c in competitors]
        sw.values([label_cell, f"=SUMIFS(KU_SV,{crit})", f"=SUMIFS(KU_CLIENT,{crit})"] + comps
                  + [f"=SUM(C{r}:{c_last}{r})", best_placed(r, hdr, c_first, c_last)], fmts)
        reg.rows[f"sd:{tag}:{name}"] = r
    last = sw.row
    total = sw.row + 1
    sw.values(["Total"] + [f"=SUM({col(i)}{first}:{col(i)}{last})" for i in range(2, 5 + n)]
              + [best_placed(total, hdr, c_first, c_last)], fmts, "bold", TOTAL_FILL)
    reg.cols["sd_all"], reg.cols["sd_best"] = all_col, col(5 + n)
    reg.rows[f"sd_{tag}_total"] = total
    return first, last


def sd_share_block(sw: SheetWriter, first: int, last: int, cfg: Config) -> None:
    competitors = cfg.competitor_names()
    n = len(competitors)
    sw.header(["Segment", "TAM", cfg.client_name] + competitors + ["All tracked domains"])
    for src in range(first, last + 2):
        style = "bold" if src == last + 1 else "body"
        sw.values([f"=A{src}", f"=B{src}"] + [f"=IFERROR({col(i)}{src}/$B{src},0)" for i in range(3, n + 5)],
                  ["text", "int"] + ["pct"] * (n + 2), style, TOTAL_FILL if style == "bold" else None)


def reg_group_codes(reg: Registry) -> List[str]:
    return [k.split(":", 1)[1] for k in reg.rows if k.startswith("group:")]


def write_segment_domain(wb: Any, reg: Registry, cfg: Config, segments: Sequence[str]) -> None:
    n = len(cfg.competitors)
    sw = SheetWriter(wb, SD_SHEET, [46, 12, 11] + [10] * n + [12, 20])
    sw.title("Clicks per group / segment and domain — in-scope market (live formulas)",
             "Competitor clicks = Σ TAM volume where the domain ranks × CTR of its position band (Assumptions) · "
             f"{cfg.client_name} = Search Console · per-domain clicks are before the per-keyword cap")
    sw.blank()
    sw.section("By group")
    groups = [(code, f"='{CODES}'!G{reg.rows[f'group:{code}']}") for code in reg_group_codes(reg)]
    sd_block(sw, reg, "KU_GROUP", groups, cfg, "group")
    sw.blank()
    sw.section("By segment")
    first, last = sd_block(sw, reg, "KU_SEGMENT", [(s, Text(s)) for s in segments], cfg, "segment")
    reg.rows["sd_seg_first"], reg.rows["sd_seg_last"] = first, last
    for i, name in enumerate([cfg.client_name] + cfg.competitor_names()):
        reg.cols[f"sd:{name}"] = col(3 + i)
    sw.blank()
    sw.section("Share of segment TAM captured by each domain")
    sd_share_block(sw, first, last, cfg)
    sw.freeze("B5")


# ── Competitor Summary ───────────────────────────────────────────────────────

def cs_head(cfg: Config) -> List[str]:
    return ["Domain", "Site", "Pool", "Confirmed", "Keywords ranking (TAM)", "Top 3", "Top 10", "Clicks in TAM",
            "Share of TAM", "Share of tracked clicks", "Keywords led", "Strongest segment",
            "Clicks, whole universe", f"All-{cfg.short} organic traffic ({cfg.data_source} etv)",
            f"TAM clicks ÷ all-{cfg.short} traffic"]


CS_FMT = ["text", "text", "text", "text", "int", "int", "int", "num1", "pct", "pct", "int", "text", "num1", "int",
          "pct"]


def cs_clicks(reg: Registry, name: str, client: bool, rank: str) -> Tuple[str, str]:
    """(clicks in TAM, clicks over the whole universe) formulas for one tracked domain."""
    if client:
        return '=SUMIFS(KU_CLIENT,KU_INTAM,"Yes")', "=SUM(KU_CLIENT)"
    m1, m2 = reg.rows["matrix_first"], reg.rows["matrix_last"]
    m = reg.cols[f"matrix:{name}"]
    return f"=SUMPRODUCT('{ASSUMPTIONS}'!${m}${m1}:${m}${m2},BAND_SEL)", f"={banded_clicks(rank, '')}"


def cs_row(reg: Registry, cfg: Config, d: Row, r: int, total_row: int, etv: Optional[float]) -> List[Any]:
    client = d["name"] == cfg.client_name
    rank = "KU_CPOS" if client else reg.cols[f"rank:{d['name']}"]
    tam_clicks, whole = cs_clicks(reg, d["name"], client, rank)
    sd = reg.cols[f"sd:{d['name']}"]
    s1, s2 = reg.rows["sd_seg_first"], reg.rows["sd_seg_last"]
    span = f"'{SD_SHEET}'!${sd}${s1}:${sd}${s2}"
    strongest = f"=IF(MAX({span})<=0,\"\",INDEX('{SD_SHEET}'!$A${s1}:$A${s2},MATCH(MAX({span}),{span},0)))"
    ranked = f'KU_INTAM,"Yes",{rank},">0"'
    return [Text(d["name"]), Text(d["target"]), Text(d["pool"]), "Yes" if d.get("confirmed", True) else "To confirm",
            f"=COUNTIFS({ranked})", f'=COUNTIFS({ranked},{rank},"<={TOP3}")', f'=COUNTIFS({ranked},{rank},"<={TOP10}")',
            tam_clicks, f"=IFERROR(H{r}/TAM_GROSS,0)", f"=IFERROR(H{r}/H${total_row},0)",
            f'=COUNTIFS(KU_INTAM,"Yes",KU_LEADER,$A{r})', strongest, whole, etv, f'=IFERROR(H{r}/N{r},"")']


def write_pool_block(sw: SheetWriter, tracked: Sequence[Row], first: int, last: int) -> None:
    sw.section("By competitor pool")
    sw.header(["Pool", "Domains", "Clicks in TAM", "Share of TAM", "Share of tracked clicks"])
    fmts = ["text", "int", "num1", "pct", "pct"]
    p_first = sw.row + 1
    for pool in dict.fromkeys(d["pool"] for d in tracked):
        r = sw.row + 1
        sw.values([pool, f"=COUNTIFS(C{first}:C{last},A{r})", f"=SUMIFS(H{first}:H{last},C{first}:C{last},A{r})",
                   f"=IFERROR(C{r}/TAM_GROSS,0)", f"=IFERROR(C{r}/H${last + 1},0)"], fmts)
    p_last = sw.row
    sw.values(["Total", f"=SUM(B{p_first}:B{p_last})", f"=SUM(C{p_first}:C{p_last})",
               f"=IFERROR(C{p_last + 1}/TAM_GROSS,0)", f"=IFERROR(C{p_last + 1}/H${last + 1},0)"], fmts, "bold",
              TOTAL_FILL)


def write_competitor_summary(wb: Any, reg: Registry, cfg: Config, etv: Dict[str, Optional[float]]) -> None:
    tracked = cfg.tracked()
    head = cs_head(cfg)
    sw = SheetWriter(wb, CS_SHEET, [18, 24, 20, 11, 12, 9, 9, 13, 10, 12, 11, 44, 13, 15, 13])
    sw.title("Competitor summary — in-scope market (live formulas)",
             "Clicks in TAM = Σ volume × CTR(position band) on the basis chosen on Assumptions · last three columns "
             f"set the TAM against each domain's whole {cfg.country} organic traffic ({cfg.data_source}, all keywords)")
    sw.blank()
    sw.header(head)
    first = sw.row + 1
    last = first + len(tracked) - 1
    for d in tracked:
        r = sw.row + 1
        sw.values(cs_row(reg, cfg, d, r, last + 1, etv.get(d["name"])), CS_FMT)
        reg.rows[f"cs:{d['name']}"] = r
    sw.values(["Total", "", "", "", "", "", "", f"=SUM(H{first}:H{last})", f"=IFERROR(H{last + 1}/TAM_GROSS,0)",
               f"=IFERROR(H{last + 1}/H{last + 1},0)", f"=SUM(K{first}:K{last})", "", f"=SUM(M{first}:M{last})",
               f"=SUM(N{first}:N{last})", f'=IFERROR(H{last + 1}/N{last + 1},"")'], CS_FMT, "bold", TOTAL_FILL)
    reg.rows["cs_first"], reg.rows["cs_last"] = first, last
    sw.autofilter(first - 1, last, len(head))
    sw.blank()
    write_pool_block(sw, tracked, first, last)
    sw.freeze("B5")


# ── Opportunities ────────────────────────────────────────────────────────────

def ku(name: str, text: bool = False, blank: bool = False) -> str:
    """Reads this row's keyword from a Keyword Universe column by its stored row number (column A)."""
    ref = f"INDEX({name},$A{{r}}-1)"
    if blank:
        return f'=IF({ref}="","",{ref})'
    return f"={ref}&\"\"" if text else f"={ref}"


def opp_columns(w: Dict[str, str], client: str) -> List[Tuple[str, str, str]]:
    score = "+".join(f"{w[f'w{i}']}*{c}{{r}}" for i, c in enumerate("OPQRS"))
    return [
        ("Universe row", "int", ""), ("Keyword", "text", ""), ("Code", "text", ku("KU_CODE", True)),
        ("Segment", "text", ku("KU_SEGMENT", True)), ("Cluster", "text", ku("KU_CLUSTER", True)),
        ("Intent", "text", ku("KU_INTENT", True)), ("Funnel", "text", ku("KU_FUNNEL", True)),
        ("In TAM", "text", ku("KU_INTAM", True)), ("Search volume", "int", ku("KU_SV")),
        ("KD", "int", ku("KU_KD", blank=True)), ("Not captured", "num1", ku("KU_UNCLAIMED")),
        ("Best rival clicks", "num1", ku("KU_BESTCLK")), ("Leader", "text", ku("KU_LEADER", True)),
        ("Gap status", "text", ku("KU_GAP", True)),
        ("Volume index", "num2", f"=IFERROR(LOG10(1+I{{r}})/LOG10(1+{w['max_sv']}),0)"),
        ("Not-captured share", "num2", "=IF(I{r}>0,K{r}/I{r},0)"),
        ("Competitor weakness", "num2",
         f'=IF(I{{r}}>0,(1-MIN(L{{r}}/I{{r}},1))*IF(M{{r}}={quote(client)},{w["lead"]},1),0)'),
        ("Ease", "num2", f'=IF(J{{r}}="",{w["ease"]},1-J{{r}}/{KD_MAX})'),
        ("Intent weight", "num2", f"=IFERROR(INDEX({w['iw']},MATCH(F{{r}},{w['intents']},0)),0)"),
        ("Score", "num1", f'=IF(H{{r}}="Yes",100*({score})/{w["sum"]},0)'),
        ("Client position", "num1", ku("KU_CPOS", blank=True)), ("Client clicks", "num1", ku("KU_CLIENT")),
        ("Best competitor", "text", ku("KU_BESTCOMP", True)), ("Client URL", "text", ku("KU_CURL", True)),
    ]


def write_weight_block(sw: SheetWriter, n_rows: int, client: str) -> Dict[str, str]:
    """Yellow inputs; returns the absolute addresses the row formulas use."""
    sw.header(["Component", "Weight", "", "Intent", "Weight"])
    top = sw.row + 1
    for (label, weight), (intent, iw) in zip(WEIGHTS, INTENT_WEIGHTS):
        sw.append([sw.cell(label), sw.cell(weight, fmt="num2", fill=INPUT_FILL), sw.cell(""), sw.cell(intent),
                   sw.cell(iw, fmt="num2", fill=INPUT_FILL)])
    bottom = sw.row
    for label, value in ((f"Weakness factor where {client} already leads", CLIENT_LEAD_WEAKNESS_FACTOR),
                         ("Ease used where KD is unknown", UNKNOWN_KD_EASE)):
        sw.append([sw.cell(label), sw.cell(value, fmt="num2", fill=INPUT_FILL)])
    data_first = sw.row + 4     # this row + 1 (the max line) + blank + header → first data row
    r = sw.append([sw.cell("Largest search volume among the rows below"),
                   sw.cell(f"=MAX(I{data_first}:I{data_first + max(n_rows, 1) - 1})", fmt="int")])
    w = {f"w{i}": f"$B${top + i}" for i in range(len(WEIGHTS))}
    w.update({"sum": f"SUM($B${top}:$B${bottom})", "intents": f"$D${top}:$D${bottom}", "iw": f"$E${top}:$E${bottom}",
              "lead": f"$B${bottom + 1}", "ease": f"$B${bottom + 2}", "max_sv": f"$B${r}"})
    return w


def opportunity_rank(row: Row, log_max: float, client: str) -> float:
    """Default-weight score at build time — only used to order the rows (the sheet recomputes it live)."""
    sv = row["sv"]
    kd = opt_num(row["kd"])
    weakness = 1 - min(row["best_competitor_clicks"] / sv, 1)
    if row["leader"] == client:
        weakness *= CLIENT_LEAD_WEAKNESS_FACTOR
    parts = [math.log10(1 + sv) / log_max, row["unclaimed"] / sv, weakness,
             1 - kd / KD_MAX if kd is not None else UNKNOWN_KD_EASE, dict(INTENT_WEIGHTS).get(row["intent"], 0)]
    return 100 * sum(wt * p for (_, wt), p in zip(WEIGHTS, parts)) / sum(wt for _, wt in WEIGHTS)


def write_opportunities(wb: Any, ordered: Sequence[Row], client: str) -> int:
    """One row per TAM keyword with volume, close variants removed; every number reads the Keyword Universe."""
    ku_row = {id(r): i for i, r in enumerate(ordered, start=2)}
    candidates = [r for r in ordered if r["in_tam"] and r["sv"] > 0 and not r["variant_of"]]
    log_max = math.log10(1 + max((r["sv"] for r in candidates), default=1)) or 1.0
    candidates.sort(key=lambda r: -opportunity_rank(r, log_max, client))
    sw = SheetWriter(wb, OPP_SHEET, [9, 40, 10, 30, 34, 13, 10, 7, 11, 7, 11, 11, 14, 20, 9, 9, 10, 8, 8, 9, 9,
                                     9, 18, 50])
    sw.title("Opportunities — weighted score (edit the yellow cells; every score recalculates)",
             "Score = 100 × Σ(weight × component) ÷ Σweights · columns C–N and U–X read the Keyword Universe by the "
             "row number in column A — filter the Keyword Universe, do not sort it")
    sw.blank()
    w = write_weight_block(sw, len(candidates), client)
    sw.blank()
    columns = opp_columns(w, client)
    header_row = sw.header([c[0] for c in columns])
    fmts = [c[1] for c in columns]
    for row in candidates:
        r = sw.row + 1
        rs = str(r)
        values = [ku_row[id(row)], sw.text_cell(row["keyword"])] + [t.replace("{r}", rs) for _, _, t in columns[2:]]
        sw.values(values, fmts)
    sw.freeze(f"C{header_row + 1}")
    sw.autofilter(header_row, sw.row, len(columns))
    return len(candidates)
