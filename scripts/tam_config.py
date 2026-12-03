"""Per-project configuration: load, validate and expose tam_config.json.

Usage: python3 <skill>/scripts/tam_config.py [--check] [--project DIR]
The project folder is --project, else $TAM_PROJECT, else the current directory. Every script takes --data DIR and
--out DIR so a regression run never overwrites a project. A bad config fails with every problem listed at once.
See references/client-config.md for the schema.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from textnorm import SCRIPTS

CONFIG_NAME = "tam_config.json"
RULES_ENTRY = "tam_rules.py"
N_BANDS = 13
CLIENT_POOL = "Client"
SHEET_NAME_MAX = 31
BAD_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
CODE_RE = re.compile(r"^[A-Z0-9]{1,6}$")
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,30}$")
SLUG_RE = re.compile(r"^[A-Za-z0-9_-]+$")
FIXED_SHEETS = {"Dashboard", "Codes", "Assumptions", "Segmentation", "Segment × Domain", "Competitor Summary",
                "Opportunities", "Competitor Brand Demand", "Keyword Universe", "Rankings Data", "GSC Data",
                "Methodology"}
# Model / Keyword Universe names an entity key must not shadow.
RESERVED_KEYS = {"keyword", "norm", "language", "sv", "sv_source", "kd", "cpc", "competition", "intent", "words",
                 "sources", "segment", "cluster", "subcluster", "relevance", "signal", "funnel", "entity", "rule_id",
                 "group", "group_code", "code", "in_tam", "captured", "unclaimed", "leader", "local_language",
                 "variant", "variant_of", "reason", "rel", "rule", "lang", "client", "gap", "origin", "volsrc",
                 "intam", "volband", "kdband", "cpcband", "gsc12", "cpos", "csrc", "posband", "curl", "ncomp",
                 "bestrank", "bestcomp", "bestclk", "compclk", "besttracked", "originseg"}
DEFAULT_OUTSIDE_EXAMPLES = "other sites, blogs, video, marketplaces"
DEFAULT_UNMATCHED = ("X · Unmatched", "X1 · No catalogue token")
log = logging.getLogger("tam_config")


class ConfigError(ValueError):
    """Every problem found in a config, one per line."""


@dataclass(frozen=True)
class Competitor:
    name: str
    target: str
    pool: str
    confirmed: bool = True
    filter: str = ""
    subdomain_pattern: str = ""

    def as_row(self) -> Dict[str, Any]:
        return {"name": self.name, "target": self.target, "pool": self.pool, "confirmed": self.confirmed,
                "filter": self.filter, "subdomain_pattern": self.subdomain_pattern}


@dataclass(frozen=True)
class Group:
    code: str
    name: str
    local_name: str
    segments: str
    holds: str


@dataclass(frozen=True)
class Entity:
    key: str
    header: str
    title: str
    sheet: str
    heading: str
    note: str
    values: Tuple[Tuple[str, str], ...]


@dataclass(frozen=True)
class GroupSheet:
    group: str
    sheet: str
    heading: str
    note: str
    label: str


@dataclass(frozen=True)
class Config:
    root: Path
    client_name: str
    client_slug: str
    client_domain: str
    country: str
    short: str
    location_code: Optional[int]
    languages: Tuple[Dict[str, str], ...]
    data_source: str
    volume_label: str
    gsc_file: Optional[Path]
    gsc_months: int
    brand_terms: Tuple[str, ...]
    competitors: Tuple[Competitor, ...]
    groups: Tuple[Group, ...]
    flags: Tuple[Tuple[str, str], ...]
    entities: Tuple[Entity, ...]
    group_sheet: Optional[GroupSheet]
    rules_dir: Path
    acronyms: Tuple[Tuple[str, str], ...]
    fold: Dict[str, str]
    filler: Tuple[str, ...]
    benchmark: Tuple[float, ...]
    min_sv: int
    catalogue_token: str
    suspect_patterns: Tuple[Tuple[str, str], ...]
    outside_examples: str
    big_name: str
    outside_notes: Dict[str, str]
    notes: Dict[str, Tuple[str, ...]]
    budget_cap: float
    seeds_file: Optional[Path]
    seeds_sheet: str
    unmatched: Tuple[str, str]
    raw: Dict[str, Any] = field(repr=False, default_factory=dict)

    @property
    def estimate_label(self) -> str:
        """client_source value when the client's clicks are priced from its own rankings."""
        return f"{self.data_source} estimate"

    def client_entry(self) -> Competitor:
        return Competitor(self.client_name, self.client_domain, CLIENT_POOL)

    def tracked(self) -> List[Dict[str, Any]]:
        """Client first, then competitors in config order — the order every sheet and tie-break uses."""
        return [self.client_entry().as_row()] + [c.as_row() for c in self.competitors]

    def competitor_names(self) -> List[str]:
        return [c.name for c in self.competitors]


# ── validation helpers ───────────────────────────────────────────────────────

def _get(obj: Mapping[str, Any], path: str, kind: type, errors: List[str], default: Any = None,
         required: bool = True) -> Any:
    value = obj.get(path.rsplit(".", 1)[-1]) if isinstance(obj, Mapping) else None
    if value is None:
        if required:
            errors.append(f"{path}: required")
        return default
    if kind is float and isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, kind) or (kind is str and not value.strip()):
        errors.append(f"{path}: expected {kind.__name__}, got {value!r}")
        return default
    return value


def _regex(pattern: Any, path: str, errors: List[str]) -> str:
    if not isinstance(pattern, str) or not pattern:
        errors.append(f"{path}: expected a non-empty regex string")
        return ""
    try:
        re.compile(pattern)
    except re.error as exc:
        errors.append(f"{path}: bad regex {pattern!r}: {exc}")
    return pattern


def _sheet_name(name: str, path: str, errors: List[str]) -> None:
    if len(name) > SHEET_NAME_MAX or BAD_SHEET_CHARS.search(name):
        errors.append(f"{path}: {name!r} is not a valid sheet name (≤{SHEET_NAME_MAX} chars, none of []:*?/\\)")
    if name in FIXED_SHEETS:
        errors.append(f"{path}: {name!r} clashes with a built-in sheet")


def _no_braces(text: str, path: str, errors: List[str]) -> None:
    if "{" in text or "}" in text:
        errors.append(f"{path}: braces are not allowed ({text!r})")


def _unique(values: Sequence[str], path: str, errors: List[str]) -> None:
    dupes = sorted({v for v in values if values.count(v) > 1})
    if dupes:
        errors.append(f"{path}: duplicates {dupes}")


# ── sections ─────────────────────────────────────────────────────────────────

def _client(raw: Mapping[str, Any], errors: List[str]) -> Dict[str, Any]:
    c = _get(raw, "client", dict, errors, {})
    name = _get(c, "client.name", str, errors, "?")
    _no_braces(name, "client.name", errors)
    slug = c.get("slug") or re.sub(r"\W+", "_", name).strip("_")
    if not SLUG_RE.match(slug):
        errors.append(f"client.slug: {slug!r} must be letters, digits, _ or -")
    return {"client_name": name, "client_slug": slug,
            "client_domain": _get(c, "client.domain", str, errors, "?").lower()}


def _languages(m: Mapping[str, Any], errors: List[str]) -> Tuple[Dict[str, str], ...]:
    langs = _get(m, "market.languages", list, errors, [])
    out = []
    for i, lang in enumerate(langs):
        path = f"market.languages[{i}]"
        item = {k: _get(lang, f"{path}.{k}", str, errors, "?") for k in ("code", "name", "script")}
        if item["script"] not in SCRIPTS and item["script"] != "?":
            errors.append(f"{path}.script: {item['script']!r} not one of {sorted(SCRIPTS)}")
        out.append(item)
    if langs == []:
        errors.append("market.languages: at least one language")
    return tuple(out)


def _market(raw: Mapping[str, Any], errors: List[str]) -> Dict[str, Any]:
    m = _get(raw, "market", dict, errors, {})
    code = m.get("location_code")
    if code is not None and (not isinstance(code, int) or isinstance(code, bool)):
        errors.append(f"market.location_code: expected an integer, got {code!r}")
    source = _get(m, "market.data_source", str, errors, "?")
    return {"country": _get(m, "market.country", str, errors, "?"), "short": _get(m, "market.short", str, errors, "?"),
            "location_code": code, "languages": _languages(m, errors), "data_source": source,
            "volume_label": m.get("volume_label") or f"{source} monthly search volume"}


def _path(root: Path, value: Any, path: str, errors: List[str]) -> Optional[Path]:
    if value in (None, ""):
        return None
    p = (root / str(value)).resolve()
    if not p.exists():
        errors.append(f"{path}: file not found: {p}")
    return p


def _client_clicks(raw: Mapping[str, Any], root: Path, errors: List[str]) -> Dict[str, Any]:
    c = _get(raw, "client_clicks", dict, errors, {})
    months = c.get("months", 12)
    if not isinstance(months, int) or isinstance(months, bool) or months <= 0:
        errors.append(f"client_clicks.months: expected a positive integer, got {months!r}")
    terms = _get(c, "client_clicks.brand_terms", list, errors, [])
    if not terms or not all(isinstance(t, str) and t.strip() for t in terms):
        errors.append("client_clicks.brand_terms: at least one non-empty brand term")
    return {"gsc_file": _path(root, c.get("gsc_file"), "client_clicks.gsc_file", errors), "gsc_months": months,
            "brand_terms": tuple(str(t).lower() for t in terms)}


def _competitors(raw: Mapping[str, Any], client: Mapping[str, Any], errors: List[str]) -> Tuple[Competitor, ...]:
    out = []
    for i, c in enumerate(_get(raw, "competitors", list, errors, [])):
        path = f"competitors[{i}]"
        if not isinstance(c, dict):
            errors.append(f"{path}: expected an object")
            continue
        name = _get(c, f"{path}.name", str, errors, f"?{i}")
        _no_braces(name, f"{path}.name", errors)
        flt = _regex(c["filter"], f"{path}.filter", errors) if c.get("filter") else ""
        sub = _regex(c["subdomain_pattern"], f"{path}.subdomain_pattern", errors) if c.get("subdomain_pattern") else ""
        out.append(Competitor(name, _get(c, f"{path}.target", str, errors, "?").lower(),
                              _get(c, f"{path}.pool", str, errors, "?"), bool(c.get("confirmed", True)), flt, sub))
    names = [c.name for c in out] + [client["client_name"]]
    _unique(names, "competitors[].name (client included)", errors)
    _unique([c.target for c in out] + [client["client_domain"]], "competitors[].target (client included)", errors)
    _unique([re.sub(r"\W+", "_", n).strip("_") for n in names], "competitors[].name as a range name", errors)
    if not out:
        errors.append("competitors: at least one competitor")
    return tuple(out)


def _groups(raw: Mapping[str, Any], errors: List[str]) -> Tuple[Group, ...]:
    out = []
    for i, g in enumerate(_get(raw, "groups", list, errors, [])):
        path = f"groups[{i}]"
        if not isinstance(g, dict):
            errors.append(f"{path}: expected an object")
            continue
        code = _get(g, f"{path}.code", str, errors, "?")
        if not CODE_RE.match(code):
            errors.append(f"{path}.code: {code!r} must be 1–6 capital letters or digits")
        segments = _get(g, f"{path}.segments", str, errors, "")
        if not re.fullmatch(r"[A-Z]*", segments):
            errors.append(f"{path}.segments: {segments!r} must be capital segment letters, e.g. 'AC'")
        out.append(Group(code, _get(g, f"{path}.name", str, errors, "?"), g.get("local_name") or "",
                         segments, g.get("holds") or ""))
    _unique([g.code for g in out], "groups[].code", errors)
    _unique([s for g in out for s in g.segments], "groups[].segments (a letter in two groups)", errors)
    if not out:
        errors.append("groups: at least one group")
    return tuple(out)


def _flags(raw: Mapping[str, Any], errors: List[str]) -> Tuple[Tuple[str, str], ...]:
    flags = raw.get("flags") or {}
    if not isinstance(flags, dict):
        errors.append("flags: expected an object {label: regex}")
        return ()
    return tuple((label, _regex(p, f"flags.{label}", errors)) for label, p in flags.items())


def _entity(e: Mapping[str, Any], path: str, errors: List[str]) -> Entity:
    key = _get(e, f"{path}.key", str, errors, "?")
    if not KEY_RE.match(key) or key in RESERVED_KEYS:
        errors.append(f"{path}.key: {key!r} must be lowercase snake_case and not a built-in column")
    values = []
    for j, pair in enumerate(_get(e, f"{path}.values", list, errors, [])):
        if not (isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str)):
            errors.append(f"{path}.values[{j}]: expected [canonical name, regex]")
            continue
        values.append((pair[0], _regex(pair[1], f"{path}.values[{j}]", errors)))
    sheet = _get(e, f"{path}.sheet", str, errors, "?")
    _sheet_name(sheet, f"{path}.sheet", errors)
    header = e.get("header") or key.replace("_", " ").title()
    return Entity(key, header, e.get("title") or header, sheet, e.get("heading") or f"{header} demand (in TAM)",
                  e.get("note") or "", tuple(values))


def _entities(raw: Mapping[str, Any], errors: List[str]) -> Tuple[Entity, ...]:
    items = raw.get("entities") or []
    if not isinstance(items, list) or not all(isinstance(e, dict) for e in items):
        errors.append("entities: expected a list of objects")
        return ()
    out = tuple(_entity(e, f"entities[{i}]", errors) for i, e in enumerate(items))
    _unique([e.key for e in out], "entities[].key", errors)
    _unique([e.sheet for e in out], "entities[].sheet", errors)
    return out


def _group_sheet(raw: Mapping[str, Any], groups: Sequence[Group], errors: List[str]) -> Optional[GroupSheet]:
    g = raw.get("group_entity_sheet")
    if not g:
        return None
    code = _get(g, "group_entity_sheet.group", str, errors, "?")
    if code not in {x.code for x in groups}:
        errors.append(f"group_entity_sheet.group: {code!r} is not a group code")
    sheet = _get(g, "group_entity_sheet.sheet", str, errors, "?")
    _sheet_name(sheet, "group_entity_sheet.sheet", errors)
    return GroupSheet(code, sheet, g.get("heading") or f"Group {code} demand (in TAM)", g.get("note") or "",
                      g.get("label") or "Entity")


def _rules(raw: Mapping[str, Any], root: Path, errors: List[str]) -> Path:
    """The folder holding the fixed-name entry module rules/tam_rules.py (static imports, no path loading)."""
    folder = (root / str(raw.get("rules_dir") or "rules")).resolve()
    if not (folder / RULES_ENTRY).exists():
        errors.append(f"rules_dir: {folder / RULES_ENTRY} not found (the rules entry module)")
    return folder


def _variants(raw: Mapping[str, Any], errors: List[str]) -> Dict[str, Any]:
    v = raw.get("variants") or {}
    acronyms = []
    for i, pair in enumerate(v.get("acronyms") or []):
        if not (isinstance(pair, list) and len(pair) == 2 and isinstance(pair[1], str)):
            errors.append(f"variants.acronyms[{i}]: expected [regex, replacement]")
            continue
        acronyms.append((_regex(pair[0], f"variants.acronyms[{i}]", errors), pair[1]))
    fold = v.get("fold") or {}
    if not isinstance(fold, dict) or not all(isinstance(a, str) and isinstance(b, str) for a, b in fold.items()):
        errors.append("variants.fold: expected an object {word: canonical word}")
        fold = {}
    filler = v.get("filler") or []
    if not isinstance(filler, list) or not all(isinstance(w, str) for w in filler):
        errors.append("variants.filler: expected a list of words")
        filler = []
    return {"acronyms": tuple(acronyms), "fold": dict(fold), "filler": tuple(filler)}


def _ctr(raw: Mapping[str, Any], errors: List[str]) -> Dict[str, Any]:
    c = raw.get("ctr") or {}
    bench = c.get("benchmark")
    if not (isinstance(bench, list) and len(bench) == N_BANDS
            and all(isinstance(x, (int, float)) and 0 <= x <= 1 for x in bench)):
        errors.append(f"ctr.benchmark: expected {N_BANDS} numbers between 0 and 1 (positions 1–10, 11–20, 21–50, "
                      "51–100)")
        bench = [0.0] * N_BANDS
    min_sv = c.get("min_sv", 100)
    if not isinstance(min_sv, int) or min_sv < 0:
        errors.append(f"ctr.min_sv: expected a non-negative integer, got {min_sv!r}")
    return {"benchmark": tuple(float(x) for x in bench), "min_sv": min_sv}


def _audit(raw: Mapping[str, Any], errors: List[str]) -> Dict[str, Any]:
    a = raw.get("audit") or {}
    token = _regex(a.get("catalogue_token"), "audit.catalogue_token", errors)
    patterns = a.get("suspect_patterns") or {}
    if not isinstance(patterns, dict):
        errors.append("audit.suspect_patterns: expected an object {label: regex}")
        patterns = {}
    return {"catalogue_token": token,
            "suspect_patterns": tuple((k, _regex(p, f"audit.suspect_patterns.{k}", errors)) for k, p in patterns.items())}


def _text(raw: Mapping[str, Any], names: Sequence[str], errors: List[str]) -> Dict[str, Any]:
    t = raw.get("text") or {}
    big_name = str(t.get("big_name") or "")
    if big_name and big_name not in names:
        errors.append(f"text.big_name: {big_name!r} is not a competitor name ({', '.join(names)})")
    notes = t.get("notes") or {}
    if not isinstance(notes, dict) or not all(isinstance(v, list) for v in notes.values()):
        errors.append("text.notes: expected an object {section: [lines]}")
        notes = {}
    return {"outside_examples": t.get("outside_examples") or DEFAULT_OUTSIDE_EXAMPLES, "big_name": big_name,
            "outside_notes": dict(t.get("outside_notes") or {}),
            "notes": {k: tuple(str(x) for x in v) for k, v in notes.items()}}


def _misc(raw: Mapping[str, Any], root: Path, errors: List[str]) -> Dict[str, Any]:
    cap = (raw.get("budget") or {}).get("cap_usd", 0)
    if not isinstance(cap, (int, float)) or cap < 0:
        errors.append(f"budget.cap_usd: expected a non-negative number, got {cap!r}")
        cap = 0
    seeds = raw.get("seeds") or {}
    unmatched = raw.get("unmatched") or {}
    return {"budget_cap": float(cap), "seeds_file": _path(root, seeds.get("file"), "seeds.file", errors),
            "seeds_sheet": seeds.get("sheet") or "Seed Keywords",
            "unmatched": (unmatched.get("segment") or DEFAULT_UNMATCHED[0],
                          unmatched.get("cluster") or DEFAULT_UNMATCHED[1])}


def build_config(raw: Mapping[str, Any], root: Path) -> Config:
    """Validates a parsed config; raises ConfigError listing every problem."""
    errors: List[str] = []
    client = _client(raw, errors)
    groups = _groups(raw, errors)
    competitors = _competitors(raw, client, errors)
    parts = {**client, **_market(raw, errors), **_client_clicks(raw, root, errors),
             "competitors": competitors, "groups": groups, "flags": _flags(raw, errors),
             "entities": _entities(raw, errors), "group_sheet": _group_sheet(raw, groups, errors),
             "rules_dir": _rules(raw, root, errors), **_variants(raw, errors), **_ctr(raw, errors),
             **_audit(raw, errors), **_text(raw, [c.name for c in competitors], errors), **_misc(raw, root, errors)}
    if errors:
        raise ConfigError(f"{root / CONFIG_NAME}: {len(errors)} problem(s)\n  - " + "\n  - ".join(errors))
    return Config(root=root, raw=dict(raw), **parts)


# ── loading + paths ──────────────────────────────────────────────────────────

def project_dir(project: Optional[str] = None) -> Path:
    return Path(project or os.environ.get("TAM_PROJECT") or os.getcwd()).resolve()


def load_config(project: Optional[str] = None) -> Config:
    root = project_dir(project)
    path = root / CONFIG_NAME
    if not path.exists():
        raise ConfigError(f"{path}: not found — run init_project.py or cd into the project folder")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path}: invalid JSON at line {exc.lineno}: {exc.msg}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: the top level must be an object")
    return build_config(raw, root)


@dataclass(frozen=True)
class Paths:
    root: Path
    data: Path
    output: Path

    @property
    def raw(self) -> Path:
        return self.data / "raw"


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project", help="project folder (default: $TAM_PROJECT or the current directory)")
    parser.add_argument("--data", help="data folder to read and write (default: <project>/data)")
    parser.add_argument("--out", help="output folder for workbooks (default: <project>/output)")


def setup(args: argparse.Namespace) -> Tuple[Config, Paths]:
    """Loads the config and resolves the folders; exits with the config problems on failure."""
    try:
        cfg = load_config(args.project)
    except ConfigError as exc:
        raise SystemExit(str(exc)) from exc
    data = Path(args.data).resolve() if args.data else cfg.root / "data"
    out = Path(args.out).resolve() if getattr(args, "out", None) else cfg.root / "output"
    return cfg, Paths(cfg.root, data, out)


def summary(cfg: Config) -> List[str]:
    return [f"client {cfg.client_name} ({cfg.client_domain}) · market {cfg.country} / {cfg.short} · "
            f"languages {', '.join(l['name'] for l in cfg.languages)} · source {cfg.data_source}",
            f"competitors {len(cfg.competitors)}: {', '.join(cfg.competitor_names())}",
            f"groups {len(cfg.groups)}: {', '.join(f'{g.code}={g.segments}' for g in cfg.groups)}",
            f"flags {len(cfg.flags)} · entities {[e.key for e in cfg.entities]} · rules {cfg.rules_dir}",
            f"GSC {cfg.gsc_file or 'none'} ÷ {cfg.gsc_months} months · brand terms {list(cfg.brand_terms)}",
            f"budget cap ${cfg.budget_cap:.2f} · location code {cfg.location_code}"]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="validate and print a summary")
    parser.add_argument("--project")
    args = parser.parse_args()
    try:
        cfg = load_config(args.project)
    except ConfigError as exc:
        raise SystemExit(str(exc)) from exc
    for line in summary(cfg):
        log.info(line)
    log.info("config OK")


if __name__ == "__main__":
    main()
