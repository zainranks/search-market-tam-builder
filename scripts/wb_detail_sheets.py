"""Market Model sheets: Segmentation and the entity demand sheets (formula tables over the Keyword Universe),
plus the Methodology writer. Entity sheets come from tam_config.json: Competitor Brand Demand is always built;
group_entity_sheet adds one sheet for a group's rule entities; each entities[] item adds one sheet."""
from __future__ import annotations

from typing import Any, Callable, List, Optional, Sequence, Tuple

from groups import Taxonomy
from tam_config import Config, Entity
from wb_common import NONE_LABEL, Row, SheetWriter, Text, group_by
from wb_inputs import CODES
from wb_names import Registry, criterion
from wb_tables import Criteria, Item, write_formula_table

IN_TAM: Criteria = (("KU_INTAM", '"Yes"'),)
WORDS_CAP = 6
BRAND_SHEET = "Competitor Brand Demand"
METHODOLOGY = "Methodology"

Dimension = Tuple[str, str, Callable[[Row], str], bool]       # (title, named range, value of a row, whole universe?)


def words_value(row: Row) -> str:
    n = int(float(row["words"] or 0))
    return f"{WORDS_CAP}+" if n >= WORDS_CAP else str(n)


def scope_value(row: Row) -> str:
    if row["in_tam"]:
        return "In TAM"
    return "Unmatched" if not row["rule_id"] else row["outside_reason"]


def field(key: str) -> Callable[[Row], str]:
    return lambda r: r.get(key) or ""


def dimensions(cfg: Config) -> List[Dimension]:
    entity_dims = [(e.title, f"KU_{e.key.upper()}", field(e.key), False) for e in cfg.entities]
    return [
        ("Scope bucket (whole universe — only 'In TAM' counts)", "KU_REASON", scope_value, True),
        ("Relevance (whole universe)", "KU_REL", field("relevance"), True),
        ("Signal (whole universe)", "KU_SIGNAL", field("signal"), True),
        ("Group", "KU_GROUP", field("group"), False),
        ("Segment", "KU_SEGMENT", field("segment"), False),
        ("Cluster", "KU_CLUSTER", field("cluster"), False),
        ("Sub-cluster", "KU_SUBCLUSTER", field("subcluster"), False),
        ("Relevance (in TAM)", "KU_REL", field("relevance"), False),
        ("Signal (in TAM)", "KU_SIGNAL", field("signal"), False),
        ("Funnel stage", "KU_FUNNEL", field("funnel"), False),
        (f"Search intent ({cfg.data_source})", "KU_INTENT", field("intent"), False),
        ("Language", "KU_LANG", field("language"), False),
        ("Entity (competitor / vertical / product)", "KU_ENTITY", field("entity"), False),
        *entity_dims,
        ("Volume source", "KU_VOLSRC", field("sv_source"), False),
        ("How the keyword entered the universe", "KU_ORIGIN", field("origin_type"), False),
        ("Seed segment that surfaced it", "KU_ORIGINSEG", field("origin_segment"), False),
        ("Volume band", "KU_VOLBAND", field("volume_band"), False),
        ("KD band", "KU_KDBAND", field("kd_band"), False),
        ("CPC band", "KU_CPCBAND", field("cpc_band"), False),
        ("Client position band", "KU_POSBAND", field("position_band"), False),
        ("Client data source", "KU_CSRC", field("client_source"), False),
        ("Gap status", "KU_GAP", field("gap_status"), False),
        ("Leader (most clicks)", "KU_LEADER", field("leader"), False),
        ("Best-placed competitor (best rank)", "KU_BESTCOMP", field("best_competitor"), False),
        ("Words in keyword", "KU_WORDS", words_value, False),
    ]


def ordered_values(rows: Sequence[Row], key: Callable[[Row], str]) -> List[str]:
    groups = group_by(rows, lambda r: key(r) or NONE_LABEL)
    return sorted(groups, key=lambda v: (-sum(r["sv"] for r in groups[v]), v))


def value_criterion(name: str, value: str) -> str:
    """The row's label cell where it equals the value; otherwise a literal ('(none)' = blank cell)."""
    if value == NONE_LABEL:
        return '""'
    if name == "KU_WORDS":
        return f'">={WORDS_CAP}"' if value.endswith("+") else value
    if name == "KU_REASON" and value == "In TAM":
        return '"Yes"'
    return "$A{r}" if value[:1] not in "<>=" else criterion(value)


def dimension_items(name: str, values: Sequence[str], base: Criteria) -> List[Item]:
    items = []
    for value in values:
        target = "KU_INTAM" if name == "KU_REASON" and value == "In TAM" else name
        items.append(Item((Text(value),), base + ((target, value_criterion(name, value)),)))
    return items


def cluster_items(rows: Sequence[Row]) -> List[Item]:
    clusters = ordered_values(rows, lambda r: r["cluster"])
    return [Item(('=IFERROR(INDEX(KU_CODE,MATCH(B{r},KU_CLUSTER,0)),"")', Text(c)), IN_TAM + (("KU_CLUSTER", "$B{r}"),))
            for c in clusters]


def subcluster_items(rows: Sequence[Row]) -> List[Item]:
    pairs = ordered_values(rows, lambda r: f"{r['cluster']}\t{r['subcluster']}")
    items = []
    for pair in pairs:
        cluster, sub = pair.split("\t")
        sub_crit = "$C{r}" if sub else '""'
        items.append(Item(('=IFERROR(INDEX(KU_CODE,MATCH(B{r},KU_CLUSTER,0)),"")', Text(cluster), Text(sub or NONE_LABEL)),
                          IN_TAM + (("KU_CLUSTER", "$B{r}"), ("KU_SUBCLUSTER", sub_crit))))
    return items


def write_dimension(sw: SheetWriter, dim: Dimension, rows: Sequence[Row]) -> None:
    title, name, key, whole = dim
    sw.blank()
    sw.section(title)
    label = title.split(" (")[0]
    if name == "KU_CLUSTER":
        write_formula_table(sw, ["Code", label], cluster_items(rows), "TAM_GROSS")
        return
    if name == "KU_SUBCLUSTER":
        write_formula_table(sw, ["Code", "Cluster", label], subcluster_items(rows), "TAM_GROSS")
        return
    base: Criteria = () if whole else IN_TAM
    items = dimension_items(name, ordered_values(rows, key), base)
    write_formula_table(sw, [label], items, "UNIVERSE_SV" if whole else "TAM_GROSS",
                        "Search volume" if whole else "TAM")


def write_segmentation(wb: Any, cfg: Config, rows: List[Row], flag_names: Sequence[Tuple[str, str]]) -> int:
    sw = SheetWriter(wb, "Segmentation", [46, 40, 30] + [12] * 12)
    sw.title("Segmentation — every dimension of the in-scope market (live SUMIFS / COUNTIFS)",
             "Each row reads the Keyword Universe through its named ranges · re-tag a keyword there or switch the CTR "
             "basis and every table follows · the first three tables cover the whole universe")
    tam = [r for r in rows if r["in_tam"]]
    dims = dimensions(cfg)
    for dim in dims:
        write_dimension(sw, dim, rows if dim[3] else tam)
    sw.blank()
    sw.section("Modifier flags (in TAM) — a keyword can carry several, so the total double counts")
    items = [Item((Text(label),), IN_TAM + ((rng, '"Yes"'),)) for label, rng in flag_names]
    write_formula_table(sw, ["Flag = Yes"], items, "TAM_GROSS", total_label="Total (sum of flags)")
    sw.freeze("B3")
    return len(dims) + 1


def entity_sheet(wb: Any, title: str, heading: str, note: str, items: List[Item], denominator: str,
                 volume_word: str, label: str, denominator_cell: Optional[Tuple[str, str]] = None) -> None:
    sw = SheetWriter(wb, title, [36] + [12] * 13)
    sw.title(heading, note)
    sw.blank()
    if denominator_cell:
        sw.append([sw.cell(denominator_cell[0], "bold"), sw.cell(denominator_cell[1], "bold", "int")])
        denominator = f"$B${sw.row}"
        sw.blank()
    write_formula_table(sw, [label], items, denominator, volume_word)
    sw.freeze(f"B{sw.row - max(len(items), 1)}")


def write_brand_sheet(wb: Any, rows: List[Row]) -> str:
    brand = [r for r in rows if r["relevance"] == "Competitor brand"]
    base: Criteria = (("KU_REL", '"Competitor brand"'),)
    entity_sheet(wb, BRAND_SHEET, "Competitor brand demand (navigational — outside the TAM)",
                 "Searches naming a competitor brand · not counted in the TAM · shows each rival's brand pull",
                 dimension_items("KU_ENTITY", ordered_values(brand, field("entity")), base), "", "Search volume",
                 "Competitor", ("All competitor-brand searches", '=SUMIFS(KU_SV,KU_REL,"Competitor brand")'))
    return BRAND_SHEET


def write_group_sheet(wb: Any, reg: Registry, cfg: Config, rows: List[Row]) -> Optional[str]:
    gs = cfg.group_sheet
    if gs is None:
        return None
    taxonomy = Taxonomy(cfg.groups)
    picked = [r for r in rows if r["in_tam"] and taxonomy.group_of(r["segment"]).code == gs.group]
    base = IN_TAM + (("KU_GROUP", f"'{CODES}'!$G${reg.rows[f'group:{gs.group}']}"),)
    entity_sheet(wb, gs.sheet, gs.heading, gs.note,
                 dimension_items("KU_ENTITY", ordered_values(picked, field("entity")), base), "TAM_GROSS", "TAM",
                 gs.label)
    return gs.sheet


def write_config_entity(wb: Any, entity: Entity, rows: List[Row]) -> str:
    name = f"KU_{entity.key.upper()}"
    picked = [r for r in rows if r["in_tam"] and r.get(entity.key)]
    entity_sheet(wb, entity.sheet, entity.heading, entity.note,
                 dimension_items(name, ordered_values(picked, field(entity.key)), IN_TAM), "TAM_GROSS", "TAM",
                 entity.header)
    return entity.sheet


def write_entity_sheets(wb: Any, reg: Registry, cfg: Config, rows: List[Row]) -> List[str]:
    sheets = [write_brand_sheet(wb, rows), write_group_sheet(wb, reg, cfg, rows)]
    sheets += [write_config_entity(wb, e, rows) for e in cfg.entities]
    return [s for s in sheets if s]


def write_methodology(wb: Any, sections: Sequence[Tuple[str, Sequence[str]]]) -> None:
    sw = SheetWriter(wb, METHODOLOGY, [140])
    sw.title("Methodology, definitions and caveats")
    for heading, lines in sections:
        sw.blank()
        sw.section(heading)
        for line in lines:
            sw.text(line)
