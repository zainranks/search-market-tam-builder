"""Create a TAM project folder from the bundled templates.

Usage: python3 <skill>/scripts/init_project.py <dir> [--force]

Creates <dir>/{inputs/gsc, inputs/exports, data, output, rules}, copies templates/tam_config.example.json to
<dir>/tam_config.json and everything in templates/rules/ to <dir>/rules/, and writes a header-only Search Console
placeholder (inputs/gsc/gsc.csv) so the example config validates before real data arrives.
Existing files are never overwritten unless --force is given; if any would be, nothing is written.
"""
from __future__ import annotations

import argparse
import logging
import shutil
import sys
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

TEMPLATES = Path(__file__).resolve().parent / "templates"
CONFIG_TEMPLATE = TEMPLATES / "tam_config.example.json"
RULES_TEMPLATES = TEMPLATES / "rules"
CONFIG_NAME = "tam_config.json"
FOLDERS = ("inputs/gsc", "inputs/exports", "data", "output", "rules")
GSC_PLACEHOLDER = "inputs/gsc/gsc.csv"
GSC_HEADER = "Query,Page,Clicks,Impressions,CTR,Position\n"
EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_MISSING_TEMPLATES = 2
log = logging.getLogger("init_project")

Copy = Tuple[Path, Path]


def plan_copies(root: Path) -> List[Copy]:
    """(source, target) for the config and every rules template (*.py; caches are skipped)."""
    copies = [(CONFIG_TEMPLATE, root / CONFIG_NAME)]
    for src in sorted(RULES_TEMPLATES.glob("*.py")):
        copies.append((src, root / "rules" / src.name))
    return copies


def existing_targets(root: Path, copies: Sequence[Copy]) -> List[Path]:
    targets = [dst for _, dst in copies] + [root / GSC_PLACEHOLDER]
    return [t for t in targets if t.exists()]


def write_files(root: Path, copies: Sequence[Copy]) -> None:
    for folder in FOLDERS:
        (root / folder).mkdir(parents=True, exist_ok=True)
        log.info("folder  %s", root / folder)
    for src, dst in copies:
        shutil.copyfile(src, dst)
        log.info("created %s", dst)
    placeholder = root / GSC_PLACEHOLDER
    placeholder.write_text(GSC_HEADER, encoding="utf-8")
    log.info("created %s (header only; replace with the client's Search Console export)", placeholder)


def log_next_steps(root: Path) -> None:
    script_dir = Path(__file__).resolve().parent
    log.info("Next steps:")
    log.info("  1. Edit %s (client, market, competitors, groups, flags, entities, text).", root / CONFIG_NAME)
    log.info("  2. Check it:  python3 %s/tam_config.py --check --project %s", script_dir, root)
    log.info("  3. Put the Search Console export in inputs/gsc/ and the Semrush exports in inputs/exports/.")
    log.info("  4. Rewrite the rules in %s (see r1_example.py).", root / "rules")
    log.info("  5. Run the pipeline: ingest_exports.py, classify.py, tam_model.py, build_deliverables.py.")


def init(root: Path, force: bool) -> int:
    if not CONFIG_TEMPLATE.exists() or not RULES_TEMPLATES.is_dir():
        log.error("templates not found under %s", TEMPLATES)
        return EXIT_MISSING_TEMPLATES
    copies = plan_copies(root)
    clashes = existing_targets(root, copies)
    if clashes and not force:
        for path in clashes:
            log.error("exists, not overwritten: %s", path)
        log.error("Nothing was written. Re-run with --force to overwrite these files.")
        return EXIT_REFUSED
    write_files(root, copies)
    log_next_steps(root)
    return EXIT_OK


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dir", type=Path, help="project folder (created if missing)")
    parser.add_argument("--force", action="store_true", help="overwrite existing files")
    args = parser.parse_args(argv)
    return init(args.dir.resolve(), args.force)


if __name__ == "__main__":
    sys.exit(main())
