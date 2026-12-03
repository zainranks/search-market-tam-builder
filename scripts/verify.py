"""Recalculate a built workbook in LibreOffice and prove no formula is broken.

Usage: python3 <skill>/scripts/verify.py <workbook>.xlsx [<reconcile>.json] [--timeout SEC] [--keep DIR]
                                         [--require-gsheets]
1. Copies the workbook to a temp folder and recalculates the copy headless in LibreOffice (its own throw-away
   profile, so a running LibreOffice is not disturbed). The original file is never modified.
2. Scans every cell of the recalculated copy for #REF! #NAME? #VALUE! #DIV/0! #N/A #NUM! #NULL!.
3. Counts formula cells and the grid size against Google Sheets' 10,000,000-cell limit.
4. With a reconcile JSON (build_deliverables.py writes data/reconcile[_TWIN_N].json), compares the recalculated
   headline numbers with the values computed in Python.
Exits 1 on any error cell, reconcile mismatch or failed recalculation; 2 when LibreOffice is missing.
Use the twin (build_deliverables.py --limit 3000) for a fast check — same formulas, fewer rows.
"""
from __future__ import annotations

import argparse
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import openpyxl

import reconcile

ERRORS = ("#REF!", "#NAME?", "#VALUE!", "#DIV/0!", "#N/A", "#NUM!", "#NULL!")
GSHEETS_CELL_LIMIT = 10_000_000
DEFAULT_TIMEOUT = 1800
INIT_TIMEOUT = 120
MAX_LISTED = 20
SOFFICE_CANDIDATES = ("soffice", "libreoffice", "/Applications/LibreOffice.app/Contents/MacOS/soffice")
MACRO_URL = "vnd.sun.star.script:Standard.Module1.RecalculateAndSave?language=Basic&location=application"
MACRO = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE script:module PUBLIC "-//OpenOffice.org//DTD OfficeDocument 1.0//EN" "module.dtd">
<script:module xmlns:script="http://openoffice.org/2000/script" script:name="Module1" script:language="StarBasic">
Sub RecalculateAndSave()
  ThisComponent.calculateAll()
  ThisComponent.store()
  ThisComponent.close(True)
End Sub
</script:module>
"""
EXIT_FAIL, EXIT_NO_OFFICE = 1, 2
log = logging.getLogger("verify")


class RecalcError(RuntimeError):
    pass


@dataclass
class Scan:
    cells: int = 0                     # grid cells (max_row × max_column per sheet), what Google Sheets counts
    formulas: int = 0
    errors: Dict[str, int] = field(default_factory=dict)
    examples: List[str] = field(default_factory=list)


def find_soffice() -> Optional[str]:
    for name in SOFFICE_CANDIDATES:
        path = shutil.which(name) or (name if os.path.isfile(name) else None)
        if path:
            return path
    return None


def office_env() -> Dict[str, str]:
    return {**os.environ, "SAL_USE_VCLPLUGIN": "svp"}


def make_profile(soffice: str, profile: Path) -> str:
    """Initialises a throw-away LibreOffice profile and installs the recalculation macro in it."""
    uri = profile.as_uri()
    subprocess.run([soffice, "--headless", "--terminate_after_init", f"-env:UserInstallation={uri}"],
                   env=office_env(), timeout=INIT_TIMEOUT, check=False, capture_output=True)
    module = profile / "user" / "basic" / "Standard" / "Module1.xba"
    if not module.parent.exists():
        raise RecalcError(f"LibreOffice did not create its profile in {profile}")
    module.write_text(MACRO, encoding="utf-8")
    return uri


def recalculate(soffice: str, work: Path, profile: Path, timeout: int) -> None:
    uri = make_profile(soffice, profile)
    before = (work.stat().st_mtime_ns, work.stat().st_size)
    try:
        subprocess.run([soffice, "--headless", "--norestore", f"-env:UserInstallation={uri}", MACRO_URL, str(work)],
                       env=office_env(), timeout=timeout, check=False, capture_output=True)
    except subprocess.TimeoutExpired as exc:
        raise RecalcError(f"LibreOffice did not finish within {timeout}s — try the twin (--limit 3000)") from exc
    if (work.stat().st_mtime_ns, work.stat().st_size) == before:
        raise RecalcError("LibreOffice ran but did not save the recalculated copy (macro not executed)")


def is_formula(value: object) -> bool:
    return (isinstance(value, str) and value.startswith("=")) or type(value).__name__ == "ArrayFormula"


def count_formulas(path: Path, scan: Scan) -> None:
    wb = openpyxl.load_workbook(path, read_only=True)
    try:
        for ws in wb.worksheets:
            rows = width = 0                  # write-only files carry no dimension tag: measure while reading
            for row in ws.iter_rows(values_only=True):
                rows, width = rows + 1, max(width, len(row))
                scan.formulas += sum(1 for v in row if is_formula(v))
            scan.cells += rows * width
    finally:
        wb.close()


def scan_errors(path: Path, scan: Scan) -> None:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    if isinstance(c.value, str) and c.value in ERRORS:
                        scan.errors[c.value] = scan.errors.get(c.value, 0) + 1
                        if len(scan.examples) < MAX_LISTED:
                            scan.examples.append(f"{ws.title}!{c.coordinate} {c.value}")
    finally:
        wb.close()


def summarise(path: Path, scan: Scan, mismatches: Optional[int], require_gsheets: bool) -> int:
    n_errors = sum(scan.errors.values())
    log.info("workbook        %s", path.name)
    log.info("formula cells   %s", f"{scan.formulas:,}")
    log.info("error cells     %s %s", f"{n_errors:,}", scan.errors or "")
    for example in scan.examples:
        log.info("  %s", example)
    fits = scan.cells <= GSHEETS_CELL_LIMIT
    log.info("grid cells      %s of Google Sheets' %s limit (%s)", f"{scan.cells:,}", f"{GSHEETS_CELL_LIMIT:,}",
             "fits" if fits else "TOO BIG for Google Sheets — split the workbook or use Excel")
    if mismatches is not None:
        log.info("reconcile       %s", "passes" if mismatches == 0 else f"{mismatches} mismatch(es)")
    failed = n_errors > 0 or bool(mismatches) or (require_gsheets and not fits)
    log.info("RESULT          %s", "FAIL" if failed else "PASS")
    return EXIT_FAIL if failed else 0


def verify(path: Path, expected: Optional[Path], timeout: int, keep: Optional[Path], require_gsheets: bool) -> int:
    soffice = find_soffice()
    if soffice is None:
        log.error("LibreOffice (soffice) not found — install it to verify formulas")
        return EXIT_NO_OFFICE
    scan = Scan()
    count_formulas(path, scan)
    with tempfile.TemporaryDirectory(prefix="tam_verify_") as tmp:
        work = Path(tmp) / path.name
        shutil.copy2(path, work)
        try:
            recalculate(soffice, work, Path(tmp) / "profile", timeout)
        except RecalcError as exc:
            log.error("recalculation failed: %s", exc)
            return EXIT_FAIL
        scan_errors(work, scan)
        mismatches = reconcile.run(work, expected) if expected else None
        if keep:
            keep.mkdir(parents=True, exist_ok=True)
            shutil.copy2(work, keep / f"{path.stem}_recalculated.xlsx")
    return summarise(path, scan, mismatches, require_gsheets)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("workbook", type=Path)
    parser.add_argument("expected", type=Path, nargs="?", help="reconcile JSON from build_deliverables.py")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="seconds for the recalculation")
    parser.add_argument("--keep", type=Path, help="folder to keep the recalculated copy in")
    parser.add_argument("--require-gsheets", action="store_true", help="fail when over the Google Sheets limit")
    args = parser.parse_args()
    for p in (args.workbook, args.expected):
        if p is not None and not p.exists():
            raise SystemExit(f"{p}: not found")
    sys.exit(verify(args.workbook.resolve(), args.expected, args.timeout, args.keep, args.require_gsheets))


if __name__ == "__main__":
    main()
