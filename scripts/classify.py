"""Rule-based classifier for the keyword universe (data/universe.csv).

Usage (nothing here calls an API):
  classify.py                        same as `run --write`
  classify.py run [--write]          classify all rows, print the summary; --write saves data/classified.csv
  classify.py rule <ID> [N]          rows a rule wins (top N by SV) + rows it matched but lost to an earlier rule
  classify.py sample <field> <value> [N]   top N rows by SV where a classified field equals value
                                     (fields: segment, cluster, subcluster, relevance, signal, funnel, rule_id, entity)
  classify.py unmatched [N] [--grep REGEX] [--source TEXT]   top unmatched rows by SV
Common options: --project DIR, --data DIR.

Rules live in the project's rules folder (tam_config.json → rules_dir, default "rules"). Its entry module has a
fixed name, tam_rules.py, and imports the rule modules statically:
    from r1_brand import RULES as R1      # the rules folder is on sys.path
    MODULES = [("r1_brand", R1), ...]     # precedence order; or a single RULES = [...]
A rule is a dict (see templates/rules/r1_example.py):
  id, tier (lower wins), all / any / none (regex lists on the normalised keyword), segment, cluster, subcluster,
  relevance (Core | Adjacent | Competitor brand | Own brand | Out of catalogue | Irrelevant),
  signal (Strong | Contextual | Ambiguous | Other sense), funnel (TOFU | MOFU | BOFU | Navigational), entity.
Within one tier, rules from earlier modules and earlier positions win.
"""
from __future__ import annotations

import argparse
import csv
import logging
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from tam_config import Config, add_common_args, setup
from textnorm import fold_pattern

RELEVANCE = {"Core", "Adjacent", "Competitor brand", "Own brand", "Out of catalogue", "Irrelevant"}
SIGNAL = {"Strong", "Contextual", "Ambiguous", "Other sense"}
FUNNEL = {"TOFU", "MOFU", "BOFU", "Navigational"}
REQUIRED = ("id", "tier", "segment", "cluster", "relevance", "signal", "funnel")
CLASS_FIELDS = ["segment", "cluster", "subcluster", "relevance", "signal", "funnel", "entity", "rule_id"]
UNMATCHED_SIGNAL = "No target token"
ENTRY_MODULE = "tam_rules"
DEFAULT_N = 40

Row = Dict[str, Any]
Modules = List[Tuple[str, List[Row]]]
log = logging.getLogger("classify")


class RuleError(ValueError):
    pass


def unmatched_row(labels: Tuple[str, str]) -> Row:
    return {"segment": labels[0], "cluster": labels[1], "subcluster": "", "relevance": "Irrelevant",
            "signal": UNMATCHED_SIGNAL, "funnel": "", "entity": "", "rule_id": ""}


def forget_other_rules(rules_dir: Path) -> None:
    """Drops modules cached from another project's rules folder: two projects may use the same module names."""
    for name, module in list(sys.modules.items()):
        path = getattr(module, "__file__", None)
        if path and Path(path).parent != rules_dir and (Path(path).parent / f"{ENTRY_MODULE}.py").exists():
            sys.modules.pop(name, None)


def read_entry(rules_dir: Path) -> Modules:
    """Imports <rules_dir>/tam_rules.py (fixed name) and returns its (module label, RULES) list."""
    folder = str(rules_dir)
    if folder in sys.path:
        sys.path.remove(folder)
    sys.path.insert(0, folder)
    forget_other_rules(rules_dir)
    sys.modules.pop(ENTRY_MODULE, None)          # reload the entry module: its imports may have changed
    import tam_rules  # noqa: E402 — the project's entry module, found through the folder above
    modules = getattr(tam_rules, "MODULES", None)
    if modules is None and isinstance(getattr(tam_rules, "RULES", None), list):
        modules = [(ENTRY_MODULE, tam_rules.RULES)]
    if not isinstance(modules, list) or not all(isinstance(m, tuple) and len(m) == 2 for m in modules):
        raise RuleError(f"{rules_dir / 'tam_rules.py'}: define MODULES = [(name, RULES), ...] or RULES = [...]")
    return modules


def compile_patterns(rule: Row, key: str) -> List["re.Pattern[str]"]:
    patterns = rule.get(key) or []
    if not isinstance(patterns, list):
        raise RuleError(f"{rule.get('id')}: '{key}' must be a list")
    try:
        return [re.compile(fold_pattern(p)) for p in patterns]
    except re.error as exc:
        raise RuleError(f"{rule.get('id')}: bad regex in '{key}': {exc}") from exc


def validate(rule: Row, module: str) -> Row:
    missing = [k for k in REQUIRED if rule.get(k) in (None, "")]
    if missing:
        raise RuleError(f"{module}:{rule.get('id')}: missing {missing}")
    for key, allowed in (("relevance", RELEVANCE), ("signal", SIGNAL), ("funnel", FUNNEL)):
        if rule[key] not in allowed:
            raise RuleError(f"{module}:{rule['id']}: {key}={rule[key]!r} not in {sorted(allowed)}")
    if not (rule.get("all") or rule.get("any")):
        raise RuleError(f"{module}:{rule['id']}: needs 'all' or 'any'")
    return {**rule, "module": module, "_all": compile_patterns(rule, "all"),
            "_any": compile_patterns(rule, "any"), "_none": compile_patterns(rule, "none")}


def prepare_rules(modules: Modules, strict: bool) -> List[Row]:
    """Validates and orders rules: (tier, module order, position)."""
    rules: List[Row] = []
    for order, (name, module_rules) in enumerate(modules):
        try:
            loaded = [validate(rule, name) for rule in module_rules]
        except RuleError as exc:  # a half-written module must not block the other authors
            if strict:
                raise
            log.warning("SKIPPED %s: %s", name, exc)
            continue
        rules += [{**r, "_order": (r["tier"], order, i)} for i, r in enumerate(loaded)]
    ids = [r["id"] for r in rules]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise RuleError(f"duplicate rule ids: {dupes}")
    return sorted(rules, key=lambda r: r["_order"])


def load_rules(rules_dir: Path, strict: bool) -> List[Row]:
    return prepare_rules(read_entry(rules_dir), strict)


def matches(rule: Row, text: str) -> bool:
    return (all(p.search(text) for p in rule["_all"])
            and (not rule["_any"] or any(p.search(text) for p in rule["_any"]))
            and not any(p.search(text) for p in rule["_none"]))


def classify_row(text: str, rules: List[Row], unmatched: Tuple[str, str]) -> Row:
    for rule in rules:
        if matches(rule, text):
            return {**{k: rule.get(k, "") or "" for k in CLASS_FIELDS[:-1]}, "rule_id": rule["id"]}
    return unmatched_row(unmatched)


def load_universe(data: Path) -> List[Row]:
    path = data / "universe.csv"
    if not path.exists():
        raise SystemExit(f"{path} not found — run ingest_exports.py (file mode) or tam_merge.py (live mode) first")
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def classify_all(cfg: Config, data: Path, strict: bool) -> Tuple[List[Row], List[Row]]:
    rules = load_rules(cfg.rules_dir, strict)
    rows = [{**row, **classify_row(row["norm"], rules, cfg.unmatched)} for row in load_universe(data)]
    return rows, rules


def sv(row: Row) -> int:
    return int(float(row["sv"])) if row.get("sv") else 0


def show(rows: List[Row], n: int) -> None:
    for row in sorted(rows, key=lambda r: -sv(r))[:n]:
        log.info("%9s | %-55s | %-9s | %-34s | %s", f"{sv(row):,}", row["keyword"][:55], row["rule_id"] or "-",
                 row["cluster"][:34], row["relevance"])


def summarise(rows: List[Row], field: str) -> None:
    totals: Dict[str, List[int]] = {}
    for row in rows:
        t = totals.setdefault(row[field], [0, 0])
        t[0] += 1
        t[1] += sv(row)
    log.info("\n%s:", field)
    for value, (count, volume) in sorted(totals.items(), key=lambda kv: -kv[1][1]):
        log.info("  %11s SV · %6s kw · %s", f"{volume:,}", f"{count:,}", value)


def cmd_run(cfg: Config, data: Path, write: bool) -> None:
    rows, rules = classify_all(cfg, data, strict=write)
    log.info("%d rules · %s rows", len(rules), f"{len(rows):,}")
    for field in ("relevance", "segment", "signal"):
        summarise(rows, field)
    if write and rows:
        out = data / "classified.csv"
        tmp = out.with_suffix(".tmp")
        with tmp.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        tmp.replace(out)
        log.info("→ %s", out)


def cmd_rule(cfg: Config, data: Path, rule_id: str, n: int) -> None:
    rows, rules = classify_all(cfg, data, strict=False)
    rule = next((r for r in rules if r["id"] == rule_id), None)
    if rule is None:
        raise SystemExit(f"rule {rule_id} not found")
    won = [r for r in rows if r["rule_id"] == rule_id]
    lost = [r for r in rows if r["rule_id"] != rule_id and matches(rule, r["norm"])]
    log.info("%s: wins %s rows / %s SV", rule_id, f"{len(won):,}", f"{sum(map(sv, won)):,}")
    show(won, n)
    log.info("\nmatched but won by an earlier rule: %s rows / %s SV", f"{len(lost):,}", f"{sum(map(sv, lost)):,}")
    show(lost, n)


def cmd_sample(cfg: Config, data: Path, field: str, value: str, n: int) -> None:
    rows, _ = classify_all(cfg, data, strict=False)
    picked = [r for r in rows if r.get(field) == value]
    log.info("%s = %s: %s rows / %s SV", field, value, f"{len(picked):,}", f"{sum(map(sv, picked)):,}")
    show(picked, n)


def cmd_unmatched(cfg: Config, data: Path, n: int, grep: Optional[str], source: Optional[str]) -> None:
    rows, _ = classify_all(cfg, data, strict=False)
    picked = [r for r in rows if not r["rule_id"]]
    if grep:
        pattern = re.compile(fold_pattern(grep))
        picked = [r for r in picked if pattern.search(r["norm"])]
    if source:
        picked = [r for r in picked if source in r["sources"]]
    log.info("unmatched: %s rows / %s SV", f"{len(picked):,}", f"{sum(map(sv, picked)):,}")
    show(picked, n)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_args(parser)
    parser.add_argument("command", nargs="?", choices=["run", "rule", "sample", "unmatched"])
    parser.add_argument("args", nargs="*")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--grep")
    parser.add_argument("--source")
    args = parser.parse_args(argv)
    if args.command is None:                      # bare `classify.py` = classify and save
        args.command, args.write = "run", True
    return args


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = parse_args(sys.argv[1:])
    cfg, paths = setup(args)
    pos = args.args
    try:
        if args.command == "run":
            cmd_run(cfg, paths.data, args.write)
        elif args.command == "rule" and pos:
            cmd_rule(cfg, paths.data, pos[0], int(pos[1]) if len(pos) > 1 else DEFAULT_N)
        elif args.command == "sample" and len(pos) >= 2:
            cmd_sample(cfg, paths.data, pos[0], pos[1], int(pos[2]) if len(pos) > 2 else DEFAULT_N)
        elif args.command == "unmatched":
            cmd_unmatched(cfg, paths.data, int(pos[0]) if pos else DEFAULT_N, args.grep, args.source)
        else:
            raise SystemExit(__doc__)
    except RuleError as exc:
        raise SystemExit(f"rule error: {exc}") from exc


if __name__ == "__main__":
    main()
