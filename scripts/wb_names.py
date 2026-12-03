"""Keyword Universe column layout and the workbook's named ranges.

This is the one place that maps a model field to a column letter. Every other sheet writes formulas against names
(KU_SV, KU_INTAM, RANK_<competitor> …), so a reader sees =SUMIFS(KU_SV,KU_INTAM,"Yes",KU_SEGMENT,$A12) instead of
'Keyword Universe'!$E$2:$E$104981. Entity columns (e.g. a city) come from tam_config.json → entities and are named
KU_<KEY>; flag columns are FLAG_1 … FLAG_n in config order.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence, Tuple

from openpyxl.utils import get_column_letter
from openpyxl.workbook.defined_name import DefinedName

KU_SHEET = "Keyword Universe"
FLAG_PREFIX = "flag: "
RANK_PREFIX = "rank: "
RANK_RANGE, FLAG_RANGE = "RANK_", "FLAG_"
TOP3, TOP10 = 3, 10

IN_TAM = ('=IF(AND(OR({REL}="Core",{REL}="Adjacent"),OR({SIGNAL}="Strong",{SIGNAL}="Contextual")),'
          '"Yes","No")')
REASON = ('=IF({INTAM}="Yes","",IF({RULE}="","Unmatched",IF(OR({REL}="Core",{REL}="Adjacent"),'
          '{SIGNAL}&" ("&{REL}&" if confirmed)",{REL})))')
CLIENT = ('=IF({CSRC}="Search Console",MIN({SV},{GSC12}/GSC_MONTHS),'
          'IF({CSRC}={ESTLIT},{SV}*SUMIF(CTR_POS,{CPOS},CTR_SEL),0))')
GAP = ('=IF({CPOS}="",IF({NCOMP}>0,"Not ranking","Nobody ranking (open)"),'
       'IF(AND({CLIENT}>0,{CLIENT}>={BESTCLK}),IF({CPOS}<=' + str(TOP3) + ',"Client leads (top 3)","Client leads"),'
       'IF({CPOS}<=' + str(TOP10) + ',"Contested (top 10)","Ranking weak (11+)")))')
LEADER = '=IF(AND({CLIENT}>0,{CLIENT}>={BESTCLK}),{CLIENTLIT},IF({BESTCLK}>0,{BESTCOMP},""))'


@dataclass(frozen=True)
class Column:
    header: str
    name: str                 # named range = KU_<name>
    key: str = ""             # model.csv field (value columns)
    fmt: str = "raw"          # number format for formula columns
    formula: str = ""         # template: {NAME} → this row's cell of that column, {RANKS} → rank cells


def _value(header: str, name: str, key: str) -> Column:
    return Column(header, name, key)


def head_columns(entities: Sequence[Tuple[str, str]]) -> List[Column]:
    """entities: (header, key) pairs from the config, placed right after the rule's own Entity column."""
    return [
        Column("Code", "CODE", formula='=IF({GROUP}="","",LEFT({GROUP},FIND(" ",{GROUP})-1)&"-"&'
                                       'LEFT({CLUSTER},FIND(" ",{CLUSTER}&" ")-1))'),
        Column("Group", "GROUP", formula='=IFERROR(INDEX(MAP_LABEL,MATCH(LEFT({SEGMENT},1),MAP_SEG,0)),"")'),
        _value("Keyword", "KEYWORD", "keyword"), _value("Language", "LANG", "language"),
        _value("Search volume", "SV", "sv"), _value("Volume source", "VOLSRC", "sv_source"),
        Column("In TAM", "INTAM", formula=IN_TAM), _value("Close variant of", "VARIANT", "variant_of"),
        Column("Outside-TAM reason", "REASON", formula=REASON), _value("Relevance", "REL", "relevance"),
        _value("Signal", "SIGNAL", "signal"), _value("Segment", "SEGMENT", "segment"),
        _value("Cluster", "CLUSTER", "cluster"), _value("Sub-cluster", "SUBCLUSTER", "subcluster"),
        _value("Funnel", "FUNNEL", "funnel"), _value("Intent", "INTENT", "intent"),
        _value("Entity", "ENTITY", "entity"),
        *[_value(header, key.upper(), key) for header, key in entities],
        _value("Rule", "RULE", "rule_id"), _value("KD", "KD", "kd"),
        _value("CPC (USD)", "CPC", "cpc"), _value("Volume band", "VOLBAND", "volume_band"),
        _value("KD band", "KDBAND", "kd_band"), _value("CPC band", "CPCBAND", "cpc_band"),
        _value("Client clicks, 12 months (Search Console)", "GSC12", "client_clicks_12m"),
        _value("Client position", "CPOS", "client_position"), _value("Client data source", "CSRC", "client_source"),
        Column("Client clicks / mo", "CLIENT", fmt="num1", formula=CLIENT),
        _value("Client position band", "POSBAND", "position_band"), _value("Client URL", "CURL", "client_url"),
    ]


TAIL_COLUMNS: List[Column] = [
    Column("Competitors ranking", "NCOMP", formula="=COUNT({RANKS})"),
    Column("Best competitor rank", "BESTRANK", formula='=IF({NCOMP}=0,"",MIN({RANKS}))'),
    Column("Best competitor", "BESTCOMP",
           formula='=IF({BESTRANK}="","",INDEX({RANKHEAD},MATCH({BESTRANK},{RANKS},0)))'),
    Column("Best competitor clicks", "BESTCLK", fmt="num1",
           formula='=IF({BESTRANK}="",0,{SV}*SUMIF(CTR_POS,{BESTRANK},CTR_SEL))'),
    Column("Competitor clicks", "COMPCLK", fmt="num1",
           formula="=IF({NCOMP}=0,0,{SV}*SUMPRODUCT(SUMIF(CTR_POS,{RANKS},CTR_SEL)))"),
    Column("Captured clicks", "CAPTURED", fmt="num1", formula="=MIN({SV},{CLIENT}+{COMPCLK})"),
    Column("Not captured by tracked domains", "UNCLAIMED", fmt="num1", formula="={SV}-{CAPTURED}"),
    Column("Best tracked position", "BESTTRACKED",
           formula='=IF(COUNT({CPOS},{RANKS})=0,"",MIN({CPOS},{RANKS}))'),
    Column("Gap status", "GAP", formula=GAP), Column("Leader", "LEADER", formula=LEADER),
    _value("Origin", "ORIGIN", "origin_type"), _value("Origin segment", "ORIGINSEG", "origin_segment"),
    _value("Words", "WORDS", "words"),
]


def safe_name(text: str) -> str:
    return re.sub(r"\W+", "_", text).strip("_")


def quote(text: str) -> str:
    """A text literal for a formula."""
    return '"' + text.replace('"', '""') + '"'


@dataclass
class Layout:
    """Column letters of the Keyword Universe for a given competitor list, entity list and row count."""
    competitors: Sequence[str]
    flags: Sequence[str]
    n_rows: int
    entities: Sequence[Tuple[str, str]] = ()
    client_name: str = "Client"
    estimate_label: str = "estimate"
    columns: List[Column] = field(init=False)
    letter: Dict[str, str] = field(init=False)

    def __post_init__(self) -> None:
        ranks = [_value(name, f"{RANK_RANGE}{safe_name(name)}", f"{RANK_PREFIX}{name}") for name in self.competitors]
        flags = [_value(f[len(FLAG_PREFIX):], f"{FLAG_RANGE}{i + 1}", f) for i, f in enumerate(self.flags)]
        self.columns = head_columns(self.entities) + ranks + TAIL_COLUMNS + flags
        self.letter = {c.name: get_column_letter(i) for i, c in enumerate(self.columns, start=1)}
        self.rank_first = self.letter[ranks[0].name]
        self.rank_last = self.letter[ranks[-1].name]

    @property
    def last_row(self) -> int:
        return self.n_rows + 1

    def ref(self, name: str) -> str:
        """Absolute data range of one column, e.g. 'Keyword Universe'!$E$2:$E$104981."""
        letter = self.letter[name]
        return f"'{KU_SHEET}'!${letter}$2:${letter}${max(self.last_row, 2)}"

    def range_name(self, name: str) -> str:
        return name if name.startswith((RANK_RANGE, FLAG_RANGE)) else f"KU_{name}"

    def rank_name(self, competitor: str) -> str:
        return f"{RANK_RANGE}{safe_name(competitor)}"

    def flag_names(self) -> Dict[str, str]:
        return {f[len(FLAG_PREFIX):]: f"{FLAG_RANGE}{i + 1}" for i, f in enumerate(self.flags)}

    def template(self, column: Column) -> str:
        """The column's formula with cell names resolved and only '{r}' (the row) left to fill."""
        cells = {name: f"{letter}{{r}}" for name, letter in self.letter.items()}
        cells["RANKS"] = f"{self.rank_first}{{r}}:{self.rank_last}{{r}}"
        cells["RANKHEAD"] = f"${self.rank_first}$1:${self.rank_last}$1"
        cells["CLIENTLIT"] = quote(self.client_name).replace("{", "{{").replace("}", "}}")
        cells["ESTLIT"] = quote(self.estimate_label).replace("{", "{{").replace("}", "}}")
        return column.formula.format(**cells)

    def names(self) -> Dict[str, str]:
        return {self.range_name(c.name): self.ref(c.name) for c in self.columns}


@dataclass
class Registry:
    """Address book of the build: named ranges plus the rows / columns one sheet's formulas point at on another."""
    names: Dict[str, str] = field(default_factory=dict)
    rows: Dict[str, int] = field(default_factory=dict)
    cols: Dict[str, str] = field(default_factory=dict)


def add_names(wb: Any, names: Dict[str, str]) -> None:
    for name, ref in names.items():
        wb.defined_names[name] = DefinedName(name, attr_text=ref)


def sheet_range(sheet: str, col: str, first: int, last: int) -> str:
    return f"'{sheet}'!${col}${first}:${col}${last}"


def criterion(value: str) -> str:
    """A SUMIFS criterion that matches the value exactly ('' matches blank cells)."""
    if value[:1] in "<>=":
        return quote("=" + value)
    return quote(value)
