"""Methodology sheet text for the Search Market Model. Every number comes from the stats dict computed in
build_deliverables.py and every name from tam_config.json — nothing client-specific is typed in here.
Client-specific lines (worked examples, open questions) go in tam_config.json → text.notes.<section key>; they are
appended to the matching section. Section keys: sources, definitions, ctr, groups, client, classification,
competitors, build, caveats."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ctr_curves import basis_names
from tam_config import Config

Section = Tuple[str, Sequence[str]]
Stats = Dict[str, Any]


def _n(x: float) -> str:
    return f"{x:,.0f}"


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x:.1%}"


def _rel(cfg: Config, path: Any) -> str:
    try:
        return str(path.relative_to(cfg.root))
    except ValueError:
        return path.name


def _languages(cfg: Config) -> str:
    names = [lang["name"] for lang in cfg.languages]
    return ", ".join(names) + (" and mixed queries" if len(names) > 1 else "")


def sources_section(s: Stats, cfg: Config) -> Section:
    tool = cfg.data_source
    where = f" ({tool} location {cfg.location_code})" if cfg.location_code else ""
    obs = " · ".join(f"{k} {v:,}" for k, v in s["source_rows"].items())
    lines = [f"Market: {cfg.country}{where}; languages: {_languages(cfg)}."]
    if cfg.seeds_file:
        lines.append(f"Seed file: {cfg.seeds_file.name} ({_n(s['seeds'])} seed queries).")
    if s["calls"]:
        calls = " · ".join(f"{k} {v:,}" for k, v in s["calls"].items())
        lines.append(f"Paid API calls: {calls}. Total spend ${s['spend']:.2f} against a ${cfg.budget_cap:,.2f} cap "
                     "(data/ledger.csv).")
    else:
        lines.append(f"No paid API calls were logged: keyword and ranking data come from {tool} exports "
                     "(data/ingest_report.json lists the files).")
    lines.append(f"Keywords carrying each source (a keyword can carry several): {obs}.")
    if cfg.gsc_file:
        lines.append(f"Search Console: {_rel(cfg, cfg.gsc_file)} — {_n(s['gsc_rows'])} Query × Page rows, "
                     f"{_n(s['gsc_queries'])} distinct queries, last {cfg.gsc_months} months.")
    lines.append(f"Every number is {tool} data or the client's own Search Console export.")
    return "Sources and spend", lines


def definitions_section(s: Stats, cfg: Config) -> Section:
    return ("Definitions", [
        f"Search volume (SV): {cfg.volume_label}, {cfg.country}. Where several sources price the same keyword, the "
        "highest-precedence source wins (volumes are not max-merged); the Volume source column names it.",
        "TAM = sum of SV over keywords whose relevance is Core or Adjacent AND whose signal is Strong or Contextual. "
        "Own brand, competitor brand, out-of-catalogue, irrelevant, ambiguous and other-sense keywords are reported "
        "separately on the Dashboard and never counted.",
        "TAM (dedup): keyword tools give a group of close variants one shared volume, so summing them counts the same "
        "searches several times. Keywords in the same cluster with the same volume AND the same canonical token set "
        "are counted once — canonical means word order ignored, prefixes and function words stripped, plurals and the "
        "configured word forms folded, acronyms expanded to one form. Keywords that add a word are never merged. "
        f"Gross TAM {_n(s['tam'])} → dedup TAM {_n(s['tam_dedup'])} ({s['dedup_cut']:.0%} removed). Use the dedup "
        "figure as the headline market size; gross is shown for comparability with keyword-tool totals. The dedup is "
        "conservative: variants Google merges but this rule does not stay double-counted.",
        "Competitor clicks on a keyword = SV × CTR of the domain's position band (Assumptions sheet). Captured "
        "clicks = client clicks + all competitor clicks on the keyword, capped at SV so capture never exceeds 100%.",
        "Market share (Share of TAM) = captured clicks ÷ SV — capture of total demand. Share of tracked clicks = a "
        "domain's clicks ÷ all tracked domains' clicks. Both are reported.",
        "Not captured (the 'unclaimed gap') = SV − captured clicks. It is NOT open demand: it holds the clicks that go "
        f"to sites outside the {s['tracked']} tracked domains ({cfg.outside_examples}), clicks on ads, and searches "
        "that end without a click.",
        "Page-1 click pool = TAM × Σ CTR of positions 1–10 — every click the ten organic page-1 results can earn. "
        "Share of the page-1 click pool = captured ÷ pool, the fair market-share read. Page-1 presence = TAM volume "
        "where the best tracked position (client or competitor) is 1–10, ÷ TAM.",
        "Gap status: Nobody ranking (open) · Not ranking (competitors rank, client does not) · Ranking weak (11+) · "
        "Contested (top 10) · Client leads (client clicks ≥ best rival) · Client leads (top 3).",
        "Opportunity score = 100 × Σ(weight × component) ÷ Σweights — weights and intent weights are the yellow "
        "cells on the Opportunities sheet and drive live formulas.",
    ])


def ctr_section(s: Stats, cfg: Config) -> Section:
    p = s["page_one"]
    tool, client = cfg.data_source, cfg.client_name
    names = basis_names(tool, client)
    gsc_line = (f"2 · {names[1]}: Σ clicks ÷ Σ impressions per band of average position, brand queries removed "
                f"(GSC Data sheet; brand terms on Assumptions). Positions 1–10 sum to {_pct(p[1])}."
                if cfg.gsc_file else
                f"2 · {names[1]}: no Search Console export was supplied, so this curve falls back as described on "
                "the Assumptions sheet; do not select it.")
    return ("CTR model — how a ranking becomes clicks", [
        "Every click figure for a competitor is search volume × CTR of its position band (1, 2 … 10, 11–20, 21–50, "
        "51–100). The band table, the three curves and the switch live on the Assumptions sheet; the CTR basis cell "
        "picks the curve and every sheet follows on recalculation.",
        f"1 · {names[0]} (default): the median of {tool}'s estimated traffic ÷ search volume over the Rankings Data "
        f"rows of non-brand keywords with SV ≥ {cfg.min_sv} — the curve {tool}'s own traffic model applies to this "
        f"market. Positions 1–10 sum to {_pct(p[0])}. With this curve the workbook reproduces {tool}'s traffic "
        "totals.",
        gsc_line,
        f"3 · {names[2]}: positions 1–10 typed from public organic-CTR studies (approximate), 11+ an own assumption. "
        f"Positions 1–10 sum to {_pct(p[2])}. It is an upper-bound scenario, not data — SERPs with ads, AI answers, "
        "video and marketplace blocks keep real CTRs below it.",
        "Whatever the curve, capture can never pass Σ CTR(1–10) on keywords where every tracked domain ranks; the "
        "scenario table on the Dashboard shows the capture each curve gives.",
    ])


def groups_section(s: Stats, cfg: Config) -> Section:
    lines = []
    for g in cfg.groups:
        local = f" ({g.local_name})" if g.local_name else ""
        holds = f": {g.holds}" if g.holds else ""
        lines.append(f"{g.code} · {g.name}{local} — segments {', '.join(g.segments) or '(none)'}{holds}.")
    example = s.get("code_example")
    eg = f" ({example})" if example else ""
    return ("Groups and codes", [
        f"Related segments are grouped one level up so the market reads in {len(cfg.groups)} blocks; every cluster "
        f"carries a code = group code + cluster code{eg}.",
        *lines,
        "The mapping is the yellow column on the Codes sheet: change a segment's group code and the Keyword "
        "Universe's Group and Code columns, and every table by group, follow on recalculation.",
    ])


def client_section(s: Stats, cfg: Config) -> Section:
    client, tool, months = cfg.client_name, cfg.data_source, cfg.gsc_months
    brand = ", ".join(cfg.brand_terms)
    if not cfg.gsc_file:
        return ("Client click basis", [
            f"No Search Console export was supplied: wherever {tool} shows {cfg.client_domain} ranking, that rank is "
            f"priced on the CTR curve ('{cfg.estimate_label}' in the 'Client data source' column).",
            f"Own-brand navigational queries (brand terms: {brand}) are excluded from TAM, capture and share.",
        ])
    return ("Client click basis", [
        f"{client} clicks come from Search Console wherever the query appears there ({_n(s['gsc_clicks_total'])} "
        f"clicks over {months} months ÷ {months} = {_n(s['gsc_clicks_month'])} clicks/month across all queries). "
        "The divisor flattens seasonality.",
        "Queries are matched to the universe after the same normalisation; clicks and impressions are summed across "
        "pages, position is impression-weighted, and the page with most clicks is shown as the client URL.",
        f"Where a keyword is not in Search Console but {tool} shows {cfg.client_domain} ranking, that rank is priced "
        "on the CTR curve instead ('Client data source' column). Clicks are capped at SV for share maths; the raw "
        f"Search Console clicks stay in their own column. Of {_n(s['gsc_clicks_month'])} monthly clicks, "
        f"{_n(s['client_in_tam'])} fall in the TAM, {_n(s['client_brand'])} on own-brand queries and "
        f"{_n(s['client_other'])} elsewhere (outside scope, or removed by the SV cap where the keyword tool reports "
        "lower volume than Search Console clicks).",
        f"Own-brand navigational queries (brand terms: {brand}) are excluded from TAM, capture and share.",
    ])


def classification_section(s: Stats, cfg: Config) -> Section:
    return ("Classification, disambiguation and precedence", [
        "Normalisation before de-duplication and matching: lowercase, punctuation and diacritics stripped, and for "
        "Arabic script alef forms → ا, ة → ه, ى → ي, ؤ → و, ئ → ي and tatweel removed. This removes exact duplicates "
        f"only; variants keep their own row and volume ({_n(s['universe'])} unique keywords).",
        f"{s['rules']} regex rules in {s['rule_modules']} module(s) ({_rel(cfg, cfg.rules_dir)}/) assign every keyword "
        f"exactly one segment, cluster and sub-cluster. Precedence: lower tier wins, first match wins inside a tier "
        f"(tiers {s['tiers'] or 'n/a'}). Keywords no rule matches go to '{cfg.unmatched[0]}'.",
        "Signal column: Strong = unambiguous catalogue token; Contextual = catalogue word plus a qualifier; Ambiguous "
        "= head term with nothing either way; Other sense = a hard non-target meaning of a catalogue word. Ambiguous "
        f"volume parked outside the TAM: {_n(s['ambiguous_sv'])} — the highest-value manual review in this model.",
        "Known limits: rules read the keyword only, not the SERP; mixed-language and misspelt queries can fall through "
        "to Unmatched.",
    ])


def competitor_section(s: Stats, cfg: Config) -> Section:
    tool = cfg.data_source
    filtered = [c.name for c in cfg.competitors if c.filter]
    lines = [f"Pools: {s['pools']}."]
    if filtered:
        lines.append(f"Multi-product domains ({', '.join(filtered)}) were counted only on keywords matching their "
                     "filter (tam_config.json → competitors[].filter) so their unrelated products do not inflate "
                     "their share.")
    lines += [f"Domains still to be confirmed with the client: {s['unconfirmed']}.",
              f"Competitor traffic is modelled (volume × CTR of the ranking position from the {tool} snapshot), not "
              "measured clicks — compare shares between domains, do not read them as analytics."]
    for name, sub, rows in s["subdomains"]:
        lines.append(f"{name}'s rankings include sites hosted on its sub-domains ({_n(sub)} of {_n(rows)} {name} "
                     f"ranking rows); they count as {name}, which flatters {name} rather than understating it.")
    lines.append(f"The Competitor Summary sets each domain's TAM clicks against its whole {cfg.country} organic "
                 f"traffic ({tool} estimate, all keywords): global brands earn most of their traffic on their brand "
                 "name and on products outside this market, which is why big names look small inside the TAM.")
    return "Competitors and pools", lines


def build_section(s: Stats, cfg: Config) -> Section:
    return ("How the workbook is built — formula mode", [
        f"Formula mode: every number is a formula over the Keyword Universe ({_n(s['universe'])} rows). The cost is "
        "a slower recalculation — expect tens of seconds in Excel, longer in Google Sheets.",
        f"Keyword Universe: navy headers are data ({cfg.data_source}, Search Console, the classification rules); green "
        f"headers are formulas reading the same row ({_n(s['ku_formulas'])} formula cells): Code and Group (Codes "
        "sheet), In TAM and Outside-TAM reason (Relevance + Signal), client clicks (Search Console ÷ months), "
        "competitor ranks → clicks (CTR table), captured, not captured, best tracked position, gap status, leader.",
        "Named ranges: every Keyword Universe column has a name (KU_SV, KU_INTAM, KU_SEGMENT …; competitor ranks "
        f"{s['rank_example']} …), so a table cell reads =SUMIFS(KU_SV,KU_INTAM,\"Yes\",KU_SEGMENT,$B12). Edit a "
        "Relevance, Signal, Segment or rank cell and every sheet follows.",
        "Filter the Keyword Universe, do not sort it: Opportunities reads it by row number (column A). The "
        "Opportunities row set (TAM keywords with volume, close variants removed) is fixed at build time; a keyword "
        "re-tagged out of the TAM scores 0.",
        "The Keyword Clusters workbook holds values at the default CTR basis (its Summary is formulas over its own "
        "tabs); the Keyword List holds values.",
        "Pipeline: ingest_exports.py (keyword-tool exports) or dataforseo_fetch.py (live pulls) → tam_merge.py "
        "(universe) → classify.py (rules) → tam_model.py (clicks, gap, dedup) → build_deliverables.py (these "
        "workbooks) → verify.py (recalculation + reconcile). Raw API responses are cached in data/raw/.",
    ])


def caveats_section(s: Stats, cfg: Config) -> Section:
    return ("Caveats", [
        f"Volumes are {cfg.volume_label}, bucketed for low-volume terms; {_n(s['null_sv'])} keywords have no volume "
        "and are kept with SV 0.",
        f"Keyword difficulty exists for {s['kd_cov']:.0%} of TAM keywords; the opportunity score uses a neutral 0.5 "
        "ease where KD is missing.",
        "The TAM is a floor for long-tail demand: keyword tools hide many very-low-volume searches and the universe "
        f"only holds what the seeds, idea expansion, {s['tracked']} domains' rankings and Search Console surfaced.",
        "Search Console clicks can exceed the tool's volume on small keywords; capping at SV keeps shares ≤100% but "
        "under-states the client on those rows.",
        f"Competitor shares depend on the {cfg.data_source} ranking snapshot and on the CTR curve chosen; the tracked "
        f"set is {s['tracked']} domains, so 'not captured' includes every other site in the SERP.",
    ])


SECTIONS: Sequence[Tuple[str, Callable[[Stats, Config], Section]]] = (
    ("sources", sources_section), ("definitions", definitions_section), ("ctr", ctr_section),
    ("groups", groups_section), ("client", client_section), ("classification", classification_section),
    ("competitors", competitor_section), ("build", build_section), ("caveats", caveats_section))


def methodology_sections(s: Stats, cfg: Config) -> List[Section]:
    """Every section, with the project's text.notes.<key> lines appended to the matching one."""
    out = []
    for key, writer in SECTIONS:
        heading, lines = writer(s, cfg)
        out.append((heading, [*lines, *cfg.notes.get(key, ())]))
    return out
