"""Dashboard of the Market Model — every number and every finding sentence is a formula over the Keyword
Universe (through its named ranges), the Assumptions sheet and the other formula sheets.

The KPI rows follow the "Headline" section label in KPI_KEYS order; reconcile.py relies on that order."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from tam_config import Config
from wb_common import TOTAL_FILL, SheetWriter, Text
from wb_inputs import ASSUMPTIONS, CODES
from wb_market_sheets import CS_SHEET, SD_SHEET
from wb_names import Registry
from wb_tables import Item, concat, metric_col, num_text, write_formula_table

DASHBOARD = "Dashboard"
HEADLINE = "Headline"
IN_TAM = (("KU_INTAM", '"Yes"'),)
SCENARIO_COLS = "ABCDEFGH"
N_SCENARIOS = 3
LEAD_GROUP = ["Code", "Group", "Local name"]
LEAD_SEGMENT = ["Code", "Segment", "Group"]
AMBIGUOUS_NOTE = "Head term with no qualifier — would be in scope if confirmed; review manually"
DEFAULT_OUTSIDE_NOTE = "Hard non-target sense of a catalogue word"
KPI_KEYS = ("tam", "dedup", "kw", "captured", "capture", "pool", "pool_share", "presence", "absent", "not_captured",
            "not_captured_pct", "client", "client_tam", "client_cap", "leader", "leader_clicks", "ambiguous")

Kpi = Tuple[str, str, str, str, str]


def outside_notes(cfg: Config) -> Dict[str, str]:
    """Generic notes per outside bucket; tam_config.json → text.outside_notes overrides any of them."""
    client = cfg.client_name
    notes = {
        "Unmatched": "No catalogue token at all (generic or unrelated words)",
        "Irrelevant": "Matched a rule but not demand for the catalogue (jobs, other senses)",
        "Competitor brand": "Navigational demand for a named competitor — see Competitor Brand Demand",
        "Out of catalogue": f"Categories {client} does not sell",
        "Own brand": f"{client} navigational queries — excluded from TAM, capture and share",
    }
    return {**notes, **cfg.outside_notes}


def client_basis(cfg: Config) -> str:
    return "Search Console" if cfg.gsc_file else f"its own rankings × CTR ({cfg.estimate_label})"


def kpis(cfg: Config) -> List[Kpi]:
    client, tracked = cfg.client_name, len(cfg.competitors) + 1
    client_note = ("Search Console, export clicks ÷ months (Assumptions)" if cfg.gsc_file
                   else f"No Search Console file: {client}'s own rankings priced on the CTR curve")
    rows: List[Kpi] = [
        ("tam", "TAM — monthly searches in scope (gross)", "=TAM_GROSS", "int",
         "Core + Adjacent keywords with a Strong / Contextual signal"),
        ("dedup", "TAM after close-variant dedup", '=SUMIFS(KU_SV,KU_INTAM,"Yes",KU_VARIANT,"")', "int",
         "Close variants that share one keyword-tool volume counted once — the headline market size"),
        ("kw", "Keywords in the TAM", '=COUNTIFS(KU_INTAM,"Yes")', "int", ""),
        ("captured", f"Clicks captured by the {tracked} tracked domains / month", '=SUMIFS(KU_CAPTURED,KU_INTAM,"Yes")',
         "int", "Volume × CTR of each domain's position, capped at volume · CTR basis on Assumptions"),
        ("capture", "Capture rate (% of TAM)", "=IFERROR({captured}/{tam},0)", "pct", ""),
        ("pool", "Page-1 click pool / month (TAM × Σ CTR of positions 1–10)", "={tam}*PAGE1_SEL", "int",
         "Every click the ten organic page-1 results can earn on this CTR basis"),
        ("pool_share", "Tracked domains' share of the page-1 click pool", "=IFERROR({captured}/{pool},0)", "pct",
         "The fair market-share read: capture against what organic page 1 can deliver"),
        ("presence", "Page-1 presence — TAM demand where a tracked domain ranks top 10",
         '=IFERROR(SUMIFS(KU_SV,KU_INTAM,"Yes",KU_BESTTRACKED,"<=10")/{tam},0)', "pct", ""),
        ("absent", "TAM demand where no tracked domain ranks in the top 100",
         '=IFERROR(SUMIFS(KU_SV,KU_INTAM,"Yes",KU_BESTTRACKED,"")/{tam},0)', "pct", ""),
        ("not_captured", "Not captured by the tracked domains / month (TAM − captured)", "={tam}-{captured}", "int",
         f"Clicks to other sites ({cfg.outside_examples}), to ads, or no click at all — not 'open' demand"),
        ("not_captured_pct", "Not captured (% of TAM)", "=IFERROR({not_captured}/{tam},0)", "pct", ""),
        ("client", f"{client} clicks / month in the TAM", '=SUMIFS(KU_CLIENT,KU_INTAM,"Yes")', "num1", client_note),
        ("client_tam", f"{client} share of TAM", "=IFERROR({client}/{tam},0)", "pct", ""),
        ("client_cap", f"{client} share of the tracked domains' clicks", "=IFERROR({client}/{captured},0)", "pct", ""),
        ("leader", "Tracked domain with the most TAM clicks", "={LEADER_NAME}", "text", ""),
        ("leader_clicks", "… its TAM clicks / month", "={LEADER_CLICKS}", "int", ""),
        ("ambiguous", "Ambiguous volume parked outside the TAM (review first)",
         '=SUMIFS(KU_SV,KU_REASON,"Ambiguous*")', "int", "Head terms that join the TAM if confirmed"),
    ]
    if tuple(r[0] for r in rows) != KPI_KEYS:
        raise RuntimeError("KPI order drifted from KPI_KEYS (reconcile.py reads the Dashboard by this order)")
    return rows


def write_kpis(sw: SheetWriter, reg: Registry, cfg: Config) -> Dict[str, str]:
    first, last = reg.rows["cs_first"], reg.rows["cs_last"]
    names, clicks = (f"'{CS_SHEET}'!${c}${first}:${c}${last}" for c in "AH")
    start = sw.row + 1
    k = {key: f"$B${start + i}" for i, key in enumerate(KPI_KEYS)}
    k["LEADER_NAME"] = f"INDEX({names},MATCH(MAX({clicks}),{clicks},0))"
    k["LEADER_CLICKS"] = f"MAX({clicks})"
    for key, label, formula, fmt, note in kpis(cfg):
        sw.append([sw.cell(label, "bold"), sw.cell(formula.format(**k), "bold", fmt), sw.cell(note, "subtitle")])
    return k


def write_scenario(sw: SheetWriter, reg: Registry) -> int:
    sw.header(["CTR basis", "Σ CTR positions 1–10", "Page-1 click pool", "Tracked domains' clicks",
               "Capture rate (% of TAM)", "Share of page-1 click pool", "Not captured (% of TAM)", "In use"])
    s = reg.rows["scenario_first"]
    fmts = ["text", "pct", "int", "int", "pct", "pct", "pct", "text"]
    for i in range(N_SCENARIOS):
        sw.values([f"='{ASSUMPTIONS}'!{c}{s + i}" for c in SCENARIO_COLS], fmts)
    return s


def group_items(reg: Registry, cfg: Config) -> List[Item]:
    best = reg.cols["sd_best"]
    items = []
    for g in cfg.groups:
        row = reg.rows[f"group:{g.code}"]
        items.append(Item((f"='{CODES}'!A{row}", f"='{CODES}'!G{row}", Text(g.local_name)),
                          IN_TAM + (("KU_GROUP", "$B{r}"),),
                          (f"='{SD_SHEET}'!{best}{reg.rows[f'sd:group:{g.code}']}",)))
    return items


def segment_items(reg: Registry, segments: Sequence[str]) -> List[Item]:
    best = reg.cols["sd_best"]
    return [Item(('=LEFT(C{r},FIND(" ",C{r}&" ")-1)&"-"&LEFT(B{r},1)', Text(seg),
                  '=IFERROR(INDEX(MAP_LABEL,MATCH(LEFT(B{r},1),MAP_SEG,0)),"??")'),
                 IN_TAM + (("KU_SEGMENT", "$B{r}"),), (f"='{SD_SHEET}'!{best}{reg.rows[f'sd:segment:{seg}']}",))
            for seg in segments]


def bucket_note(name: str, notes: Dict[str, str]) -> str:
    if name in notes:
        return notes[name]
    if name.startswith("Ambiguous"):
        return notes.get("Ambiguous", AMBIGUOUS_NOTE)
    return notes.get("default", DEFAULT_OUTSIDE_NOTE)


def write_outside(sw: SheetWriter, buckets: Sequence[str], cfg: Config) -> None:
    sw.section("Outside the in-scope market — reported separately, never counted in the TAM")
    sw.header(["Bucket", "Keywords", "Search volume", "% of all search volume", "Client clicks", "What it is"])
    fmts = ["text", "int", "int", "pct", "num1", "text"]
    notes = outside_notes(cfg)
    first = sw.row + 1
    for name in buckets:
        r = sw.row + 1
        sw.values([Text(name), f"=COUNTIFS(KU_REASON,$A{r})", f"=SUMIFS(KU_SV,KU_REASON,$A{r})",
                   f"=IFERROR(C{r}/UNIVERSE_SV,0)", f"=SUMIFS(KU_CLIENT,KU_REASON,$A{r})", bucket_note(name, notes)],
                  fmts)
    last = max(sw.row, first)
    total = last + 1
    sw.values(["Total outside", f"=SUM(B{first}:B{last})", f"=SUM(C{first}:C{last})", f"=IFERROR(C{total}/UNIVERSE_SV,0)",
               f"=SUM(E{first}:E{last})", ""], fmts, "bold", TOTAL_FILL)
    sw.values(["Check: TAM + outside = whole universe", "", f"=TAM_GROSS+C{total}", "",
               "", f'=IF(ABS(TAM_GROSS+C{total}-UNIVERSE_SV)<1,"✓ reconciles","✗ check the Outside-TAM reason column")'],
              fmts, "bold")


def possessive(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def big_name_line(reg: Registry, cfg: Config, big_name: Optional[str]) -> Optional[str]:
    """The tracked domain whose whole-market traffic dwarfs its TAM clicks (chosen in build_deliverables)."""
    row = reg.rows.get(f"cs:{big_name}") if big_name else None
    if not row:
        return None
    comp = next((c for c in cfg.competitors if c.name == big_name), None)
    rest = "The rest is its brand name and other products"
    if comp is not None and comp.subdomain_pattern:
        rest += f", plus customer sites on {comp.target} sub-domains"
    return concat(f"Big names are small in this market: {possessive(big_name)} {cfg.data_source} traffic across all "
                  f"{cfg.country} keywords is ", num_text(f"'{CS_SHEET}'!N{row}"), " a month, but its TAM keywords "
                  "bring ", num_text(f"'{CS_SHEET}'!H{row}"), f". {rest}.")


def findings(k: Dict[str, str], reg: Registry, groups: Tuple[int, int], cfg: Config,
             big_name: Optional[str]) -> List[str]:
    g1, g2 = groups
    tam_col, label_col = metric_col(len(LEAD_GROUP), "TAM"), "B"
    top = f"MAX({tam_col}{g1}:{tam_col}{g2})"
    top_label = f"INDEX({label_col}{g1}:{label_col}{g2},MATCH({top},{tam_col}{g1}:{tam_col}{g2},0))"
    bench = f"'{ASSUMPTIONS}'!E{reg.rows['scenario_first'] + 2}"
    client = cfg.client_name
    lines = [
        concat("The in-scope market is ", num_text(k["tam"]), " searches a month (", num_text(k["dedup"]),
               " after close-variant dedup) across ", num_text(k["kw"]), " keywords; the largest group is ",
               f"§{top_label}", " with ", num_text(f"IFERROR({top}/{k['tam']},0)", "0%"), " of it."),
        concat("On the ", "§CTR_NAME", f" CTR curve the {len(cfg.competitors)} competitors and {client} capture ",
               num_text(k["captured"]), " clicks a month: ", num_text(k["capture"], "0.0%"), " of the TAM, or ",
               num_text(k["pool_share"], "0.0%"), " of the ", num_text(k["pool"]),
               " clicks organic page 1 can deliver."),
        concat("Why most of the TAM is 'not captured': the tracked domains reach page 1 on only ",
               num_text(k["presence"], "0%"), " of TAM demand and are absent from the top 100 on ",
               num_text(k["absent"], "0%"), f". Those searches click other sites ({cfg.outside_examples}), ads, or "
               "nothing, so the gap is not open demand waiting for a page."),
        concat("The CTR curve sets the ceiling: positions 1–10 together earn ", num_text("PAGE1_SEL", "0%"),
               " of searches on this basis, so at least ", num_text("1-PAGE1_SEL", "0%"), " of searches never "
               "click an organic page-1 result. Even the generous benchmark curve lifts the tracked domains only to ",
               num_text(bench, "0.0%"), " of the TAM."),
        concat(f"{client} earns ", num_text(k["client"]), f" clicks a month in the TAM ({client_basis(cfg)}): ",
               num_text(k["client_tam"], "0.00%"), " of the TAM and ", num_text(k["client_cap"], "0.0%"),
               " of the tracked domains' clicks. ", "§" + k["leader"], " leads the tracked set with ",
               num_text(k["leader_clicks"]), " TAM clicks a month."),
        concat("Review first: ", num_text(k["ambiguous"]), " searches a month sit in 'Ambiguous', head terms that "
               "join the TAM if confirmed."),
    ]
    big = big_name_line(reg, cfg, big_name)
    if big:
        lines.insert(4, big)
    return lines


def write_dashboard(wb: Any, reg: Registry, cfg: Config, segments: Sequence[str], buckets: Sequence[str],
                    built: str, big_name: Optional[str]) -> None:
    sw = SheetWriter(wb, DASHBOARD, [30, 44, 26] + [12] * 12 + [22])
    sw.title(f"{cfg.client_name} — Search Market Model · {cfg.country}",
             f"Built {built} · every number below is a formula over the Keyword Universe · demand = "
             f"{cfg.volume_label} · client clicks = {client_basis(cfg)} · competitor clicks = volume × CTR of position")
    sw.append([sw.cell('="CTR basis in use: "&CTR_NAME&"  (change it on Assumptions, cell B6)"', "bold")])
    sw.section(HEADLINE)
    k = write_kpis(sw, reg, cfg)
    sw.blank()
    sw.section("Scenario — the CTR assumption decides how much of the TAM any set of sites can capture")
    write_scenario(sw, reg)
    sw.blank()
    sw.section("In-scope market by group (codes on the Codes sheet)")
    g1, g2, _ = write_formula_table(sw, LEAD_GROUP, group_items(reg, cfg), "TAM_GROSS",
                                    tail_headers=["Best-placed competitor"],
                                    total_tail=[f"='{SD_SHEET}'!{reg.cols['sd_best']}{reg.rows['sd_group_total']}"])
    sw.blank()
    sw.section("In-scope market by segment")
    write_formula_table(sw, LEAD_SEGMENT, segment_items(reg, segments), "TAM_GROSS",
                        tail_headers=["Best-placed competitor"])
    sw.blank()
    write_outside(sw, buckets, cfg)
    sw.blank()
    sw.section("What the numbers say (sentences are formulas — they update with the data and the CTR basis)")
    for line in findings(k, reg, (g1, g2), cfg, big_name):
        sw.append([sw.cell(line, wrap=False)])
    sw.freeze("B4")
