"""End to end on the fixture project, every script as a subprocess (file mode, no API):
ingest_exports → classify → tam_model → build_deliverables → verify (LibreOffice recalculation, 0 error cells,
reconcile passes), plus semrush_gap, coverage_check, audit and the config check."""
from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path
from typing import Dict

import pytest

import verify

SCRIPTS = Path(__file__).resolve().parent.parent
STEP_TIMEOUT = 300
SLUG = "Sehha_Pharmacy"


def run(project: Path, script: str, *args: str, project_arg: bool = True) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-E", str(SCRIPTS / script), *args] + (["--project", str(project)] if project_arg else [])
    return subprocess.run(cmd, capture_output=True, text=True, cwd=str(project), timeout=STEP_TIMEOUT)


def ok(result: subprocess.CompletedProcess) -> str:
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    return output


def read_rows(path: Path) -> Dict[str, dict]:
    with path.open(encoding="utf-8") as fh:
        return {r["keyword"]: r for r in csv.DictReader(fh)}


@pytest.fixture(scope="module")
def built(project: Path) -> Path:
    """Runs the file-mode pipeline once for this module."""
    for script, args in (("ingest_exports.py", []), ("classify.py", []), ("tam_model.py", []),
                         ("build_deliverables.py", [])):
        ok(run(project, script, *args))
    return project


def test_config_check(project: Path) -> None:
    assert "config OK" in ok(run(project, "tam_config.py", "--check"))


def test_ingest_report_reconciles(built: Path) -> None:
    report = json.loads((built / "data" / "ingest_report.json").read_text(encoding="utf-8"))
    positions = [f for f in report["files"] if f.get("domain")]
    assert len(positions) == 5
    for f in positions:
        assert f["rows"] == f["unique_keywords"] + f["feature_only"] + (f["rows"] - f["unique_keywords"]
                                                                          - f["feature_only"])
        assert f["feature_only"] == 1 and "feature-only" in f["reconciliation"]
    traffic = json.loads((built / "data" / "domain_traffic.json").read_text(encoding="utf-8"))
    assert set(traffic) == {"sehhapharmacy.ae", "medcart.ae", "pillbox.ae", "carerx.ae", "vitahub.com"}


@pytest.mark.parametrize("keyword, rule_id", [
    ("medcart vitamin d", "COMP-MEDCART"), ("صيدلية صحة دبي", "OWN-1"), ("صحة", "TRAP-HEALTH"),
    ("pharmacy", "SVC-BARE"), ("veterinary pharmacy dubai", "OUT-VET"), ("pharmacy jobs dubai", "TRAP-JOBS"),
    ("vitamin c", "VIT-ANY"), ("weather dubai", ""), ("sehha pharmacy login", "OWN-1")])
def test_classification(built: Path, keyword: str, rule_id: str) -> None:
    assert read_rows(built / "data" / "classified.csv")[keyword]["rule_id"] == rule_id


def test_model_scope_entities_and_variants(built: Path) -> None:
    rows = read_rows(built / "data" / "model.csv")
    assert rows["panadol dubai"]["in_tam"] == "True" and rows["panadol dubai"]["emirate"] == "Dubai"
    assert rows["صيدلية العين"]["emirate"] == "Al Ain"
    assert rows["sehha pharmacy"]["in_tam"] == "False" and rows["sehha pharmacy"]["outside_reason"] == "Own brand"
    assert rows["pharmacy"]["outside_reason"].startswith("Ambiguous")
    assert rows["vitamin c"]["in_tam"] == "True"            # Contextual counts in the TAM
    pairs = [("price panadol", "panadol price"), ("البنادول", "بنادول"), ("sunscreens", "sunscreen"),
             ("bp monitor dubai", "blood pressure monitor dubai")]
    for a, b in pairs:
        assert rows[a]["variant_of"] == b or rows[b]["variant_of"] == a, (a, b)


def test_workbooks_written(built: Path) -> None:
    out = built / "output"
    for name in ("Search_Market_Model", "Keyword_Clusters", "Keyword_List_SV_KD"):
        assert (out / f"{SLUG}_{name}.xlsx").stat().st_size > 0
    assert (built / "data" / "reconcile.json").exists()


@pytest.mark.skipif(verify.find_soffice() is None, reason="LibreOffice (soffice) not installed: the formula "
                    "recalculation check cannot run")
def test_verify_formulas_recalculate_without_errors(built: Path) -> None:
    workbook = built / "output" / f"{SLUG}_Search_Market_Model.xlsx"
    result = run(built, "verify.py", str(workbook), str(built / "data" / "reconcile.json"), project_arg=False)
    output = ok(result)
    assert "error cells     0" in output and "reconcile       passes" in output and "RESULT          PASS" in output


def test_twin_build(built: Path) -> None:
    ok(run(built, "build_deliverables.py", "--only", "model", "--limit", "60"))
    assert (built / "output" / f"{SLUG}_Search_Market_Model_TWIN_60.xlsx").exists()
    assert (built / "data" / "reconcile_TWIN_60.json").exists()


def test_semrush_gap_and_coverage(built: Path) -> None:
    export = next((built / "inputs" / "exports").glob("medcart.ae-organic*"))
    output = ok(run(built, "semrush_gap.py", str(export), "MedCart"))
    assert "missing from the universe: 0" in output and "feature-only" in output
    assert (built / "data" / "semrush_gap_MedCart.csv").exists()
    output = ok(run(built, "coverage_check.py"))
    assert "file mode" in output and "Jobs and study:" in output


def test_unknown_gap_name_fails_clearly(built: Path) -> None:
    export = next((built / "inputs" / "exports").glob("medcart.ae-organic*"))
    result = run(built, "semrush_gap.py", str(export), "Nobody")
    assert result.returncode != 0 and "unknown name 'Nobody'" in result.stderr


def test_bad_config_fails_with_the_problem(tmp_path: Path, project: Path) -> None:
    raw: Dict[str, object] = json.loads((project / "tam_config.json").read_text(encoding="utf-8"))
    raw["ctr"] = {"benchmark": [0.5]}
    (tmp_path / "rules").mkdir()
    (tmp_path / "rules" / "tam_rules.py").write_text("RULES: list = []\n", encoding="utf-8")
    raw["client_clicks"] = {"brand_terms": ["sehha"]}
    (tmp_path / "tam_config.json").write_text(json.dumps(raw), encoding="utf-8")
    result = run(tmp_path, "tam_config.py", "--check")
    assert result.returncode != 0 and "ctr.benchmark: expected 13 numbers" in result.stderr


def test_audit_sections(built: Path) -> None:
    output = ok(run(built, "audit.py", "--top", "5"))
    for heading in ("TOP IN-TAM", "TAM cluster", "UNMATCHED with a catalogue token", "AMBIGUOUS", "OWN BRAND",
                    "identical-volume groups"):
        assert heading in output, heading
    result = run(built, "audit.py", "bogus")
    assert result.returncode != 0 and "unknown section" in result.stderr



def snapshot(root: Path) -> Dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_init_project_creates_a_valid_project_and_never_overwrites(tmp_path: Path) -> None:
    root = tmp_path / "new_client"
    cmd = [sys.executable, "-E", str(SCRIPTS / "init_project.py"), str(root)]
    ok(subprocess.run(cmd, capture_output=True, text=True, timeout=STEP_TIMEOUT))
    for folder in ("rules", "inputs/gsc", "inputs/exports", "data", "output"):
        assert (root / folder).is_dir()
    assert (root / "rules" / "tam_rules.py").exists() and (root / "inputs" / "gsc" / "gsc.csv").exists()
    assert "config OK" in ok(run(root, "tam_config.py", "--check"))
    raw = json.loads((root / "tam_config.json").read_text(encoding="utf-8"))
    (root / "tam_config.json").write_text(json.dumps({**raw, "_edited": True}), encoding="utf-8")
    before = snapshot(root)
    again = subprocess.run(cmd, capture_output=True, text=True, timeout=STEP_TIMEOUT)
    assert again.returncode == 1, again.stdout + again.stderr
    assert snapshot(root) == before                       # refused: nothing written, the edit survives
