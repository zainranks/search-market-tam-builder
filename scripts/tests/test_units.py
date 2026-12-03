"""Unit tests: text normalisation, CTR bands, rule precedence, close variants, config validation, the DataForSEO
budget / ledger (network stubbed), pull completeness, the export row breakdown and the formula error scan."""
from __future__ import annotations

import copy
from pathlib import Path

import openpyxl
import pytest

import classify
import ctr_curves
import dataforseo_fetch
import dfs_client as dfs
import fixture_project
import verify
from ingest_exports import Breakdown, position_rows
from tam_config import ConfigError, build_config, load_config
from textnorm import fold_pattern, language_code_of, normalise
from variants import VariantRules, mark_close_variants

LANGS = ({"code": "ar", "name": "Arabic", "script": "Arabic"}, {"code": "en", "name": "English", "script": "Latin"})
UNMATCHED = ("X · Unmatched", "X1 · No catalogue token")
CURVE = [0.3, 0.2, 0.1, 0.08, 0.06, 0.05, 0.04, 0.03, 0.02, 0.015, 0.01, 0.002, 0.001]


# ── textnorm ──────────────────────────────────────────────────────────────────

def test_normalise_arabic_and_latin() -> None:
    assert normalise("الصيدلية  أونلاين!") == "الصيدليه اونلاين"
    assert normalise("صَيْدَلِيَّة") == "صيدليه"
    assert normalise("Vitamin-D 1000IU") == "vitamin d 1000iu"
    assert normalise("مستشفى  إسعاف") == "مستشفي اسعاف"


def test_fold_pattern_matches_normalised_text() -> None:
    assert fold_pattern("صيدلية|أوميغا") == "صيدليه|اوميغا"
    assert language_code_of("فيتامين d", LANGS) == "ar"
    assert language_code_of("vitamin d", LANGS) == "en"


# ── CTR bands ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("rank, band", [(1, 0), (10, 9), (11, 10), (20, 10), (21, 11), (50, 11), (51, 12),
                                        (100, 12), (101, None), (0, None)])
def test_band_of(rank: int, band: int) -> None:
    assert ctr_curves.band_of(rank) == band


def test_gsc_band_rounds_half_up_and_ctr_lookup() -> None:
    assert ctr_curves.gsc_band_of(10.4) == 9
    assert ctr_curves.gsc_band_of(10.5) == 10
    assert ctr_curves.ctr(5, CURVE) == CURVE[4]
    assert ctr_curves.ctr(None, CURVE) == 0.0
    assert ctr_curves.ctr(150, CURVE) == 0.0


# ── classify precedence ───────────────────────────────────────────────────────

def rule(rid: str, tier: int, cluster: str, **patterns: list) -> dict:
    return {"id": rid, "tier": tier, "segment": "A · Test", "cluster": cluster, "relevance": "Core",
            "signal": "Strong", "funnel": "BOFU", **patterns}


def test_lower_tier_wins_then_module_order_then_position() -> None:
    first = [rule("LATE", 50, "A2", any=["vitamin"]), rule("EARLY-POS", 30, "A1", any=["vitamin d"]),
             rule("SECOND-POS", 30, "A3", any=["vitamin"])]
    second = [rule("OTHER-MODULE", 30, "A4", any=["vitamin"])]
    rules = classify.prepare_rules([("m1", first), ("m2", second)], strict=True)
    assert classify.classify_row("vitamin d", rules, UNMATCHED)["rule_id"] == "EARLY-POS"
    assert classify.classify_row("vitamin c", rules, UNMATCHED)["rule_id"] == "SECOND-POS"
    assert classify.classify_row("zinc", rules, UNMATCHED)["cluster"] == UNMATCHED[1]


def test_all_any_none_and_arabic_folding() -> None:
    rules = classify.prepare_rules([("m", [
        rule("BOTH", 10, "A1", all=["سعر", "صيدلية"], none=["وظائف"]),
        rule("ANY", 20, "A2", any=["صيدلية"])])], strict=True)
    assert classify.classify_row(normalise("سعر صيدلية"), rules, UNMATCHED)["rule_id"] == "BOTH"
    assert classify.classify_row(normalise("وظائف صيدلية سعر"), rules, UNMATCHED)["rule_id"] == "ANY"


@pytest.mark.parametrize("bad, message", [
    ({"tier": None}, "missing"), ({"relevance": "Maybe"}, "relevance"), ({"any": ["("]}, "bad regex"),
    ({"any": None}, "needs 'all' or 'any'")])
def test_bad_rules_fail_with_a_clear_message(bad: dict, message: str) -> None:
    broken = {**rule("R1", 10, "A1", any=["x"]), **bad}
    with pytest.raises(classify.RuleError, match=message):
        classify.prepare_rules([("m", [broken])], strict=True)


def test_duplicate_ids_and_lenient_mode() -> None:
    with pytest.raises(classify.RuleError, match="duplicate rule ids"):
        classify.prepare_rules([("m1", [rule("R1", 10, "A1", any=["x"])]),
                                ("m2", [rule("R1", 10, "A1", any=["y"])])], strict=True)
    rules = classify.prepare_rules([("ok", [rule("R1", 10, "A1", any=["x"])]),
                                    ("half-written", [{"id": "R2"}])], strict=False)
    assert [r["id"] for r in rules] == ["R1"]


def test_fixture_rules_load_through_the_entry_module(project: Path) -> None:
    rules = classify.load_rules(project / "rules", strict=True)
    assert len(rules) == 25
    assert classify.classify_row(normalise("medcart vitamin d"), rules, UNMATCHED)["rule_id"] == "COMP-MEDCART"


# ── close variants ────────────────────────────────────────────────────────────

def test_canonical_tokens() -> None:
    v = VariantRules([("blood pressure", " bp ")], {"فيتامينات": "فيتامين"}, [], ["en", "ar"])
    assert v.canonical_tokens("blood pressure monitor") == v.canonical_tokens("bp monitors")
    assert v.canonical_tokens("e r p") == frozenset({"erp"})
    assert v.canonical_tokens("البنادول") == v.canonical_tokens("بنادول")
    assert v.canonical_tokens("فيتامينات") == v.canonical_tokens("فيتامين")
    assert v.canonical_tokens("price panadol") == v.canonical_tokens("panadol price")


def test_mark_close_variants_keeps_one_volume() -> None:
    def row(keyword: str, clicks: float = 0) -> dict:
        return {"keyword": keyword, "norm": keyword, "cluster": "A1", "sv": 500.0, "in_tam": True,
                "client_clicks": clicks, "sv_source": "Keyword export"}
    rows = [row("panadol price"), row("price panadol", clicks=3), row("panadol")]
    mark_close_variants(rows, VariantRules([], {}, [], ["en"]))
    by_kw = {r["keyword"]: r for r in rows}
    assert by_kw["panadol price"]["variant_of"] == "price panadol"      # most client clicks is the representative
    assert by_kw["price panadol"]["dedup_sv"] == 500.0 and by_kw["panadol price"]["dedup_sv"] == 0
    assert by_kw["panadol"]["variant_of"] == ""


# ── config validation ─────────────────────────────────────────────────────────

def test_fixture_config_is_valid(project: Path) -> None:
    cfg = load_config(str(project))
    assert cfg.competitor_names() == ["MedCart", "PillBox", "CareRx", "VitaHub"]
    assert cfg.tracked()[0]["name"] == "Sehha Pharmacy"


def test_bad_config_lists_every_problem(project: Path) -> None:
    raw = copy.deepcopy(fixture_project.config())
    raw["client"].pop("domain")
    raw["groups"][0]["code"] = "bad code"
    raw["groups"][1]["segments"] = "A"                    # letter A is already in group MED
    raw["ctr"]["benchmark"] = [0.3, 0.2]
    raw["flags"]["Broken"] = "("
    raw["text"]["big_name"] = "Nobody"
    raw["competitors"].append({"name": "MedCart", "target": "other.ae", "pool": "x"})
    with pytest.raises(ConfigError) as err:
        build_config(raw, project)
    text = str(err.value)
    for expected in ("client.domain", "must be 1–6 capital letters", "a letter in two groups", "ctr.benchmark",
                     "flags.Broken: bad regex", "text.big_name: 'Nobody'", "competitors[].name"):
        assert expected in text, expected


def test_missing_rules_and_invalid_json(tmp_path: Path) -> None:
    raw = fixture_project.config()
    raw["client_clicks"].pop("gsc_file")
    with pytest.raises(ConfigError, match="tam_rules.py"):
        build_config(raw, tmp_path)
    (tmp_path / "tam_config.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid JSON at line 1"):
        load_config(str(tmp_path))


# ── DataForSEO budget, ledger and pagination (network stubbed) ─────────────────

def fake_task(rows: int, cost: float) -> dict:
    return {"status_code": dfs.STATUS_OK, "cost": cost, "result": [{"items_count": rows, "items": [{}] * rows}]}


def session(tmp_path: Path, cap: float) -> dfs.Session:
    return dfs.Session("Basic test", dfs.Budget(cap, tmp_path / "ledger.csv"), dfs.prices_from({}))


def test_paid_call_records_cost_and_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(dfs, "post", lambda url, task, auth: calls.append(url) or fake_task(7, 0.02))
    s = session(tmp_path, cap=1.0)
    status, task = dfs.paid_call(s, dfs.LABS + "keyword_suggestions/live", {}, "seed-1", 0, 0.2)
    assert status == "ok" and task is not None and len(calls) == 1
    ledger = dfs.read_ledger(tmp_path / "ledger.csv")
    assert ledger[0]["endpoint"] == "keyword_suggestions/live" and ledger[0]["rows"] == "7"
    assert dfs.spent(tmp_path / "ledger.csv") == pytest.approx(0.02)


def test_cap_refuses_before_any_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(dfs, "post", lambda url, task, auth: calls.append(url) or fake_task(1, 0.01))
    s = session(tmp_path, cap=0.1)
    assert dfs.paid_call(s, dfs.ADS + "search_volume/live", {}, "batch-1", 0, 0.2) == ("capped", None)
    assert calls == [] and not (tmp_path / "ledger.csv").exists()


def test_api_error_is_logged_with_its_charge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(url: str, task: dict, auth: str) -> dict:
        raise dfs.ApiError("task 40501 invalid field", cost=0.0)
    monkeypatch.setattr(dfs, "post", failing)
    s = session(tmp_path, cap=1.0)
    assert dfs.paid_call(s, dfs.LABS + "ranked_keywords/live", {}, "x.ae", 1000, 0.2) == ("error", None)
    assert dfs.read_ledger(tmp_path / "ledger.csv")[0]["status"].startswith("error")
    assert s.budget.reserved == pytest.approx(0.0)


def test_credentials_come_only_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(dfs.ENV_LOGIN, raising=False)
    monkeypatch.setenv(dfs.ENV_PASSWORD, "not-a-real-secret")
    with pytest.raises(SystemExit) as err:
        dfs.auth_header()
    assert "not-a-real-secret" not in str(err.value)
    with pytest.raises(SystemExit, match="budget.prices"):
        dfs.prices_from({"budget": {"prices": {"labs_call": -1, "typo": 1}}})


def test_completeness_statuses(tmp_path: Path) -> None:
    ranked = tmp_path / "raw" / "ranked"
    pages = {"full.ae__0": (3, 3), "cut.ae__0": (5, 2), "empty.ae__0": (None, 0), "moved.ae__0": (2, 3)}
    for stem, (total, n) in pages.items():
        dfs.save_json(ranked / f"{stem}.json", {"total_count": total, "items": [{}] * n if n else None})
    tracked = [{"name": t.split(".")[0], "target": t} for t in ("full.ae", "cut.ae", "empty.ae", "moved.ae", "none.ae")]
    status = {r["target"]: r["status"] for r in dataforseo_fetch.completeness(tmp_path / "raw", tracked)}
    assert status["full.ae"] == "complete" and status["cut.ae"] == "INCOMPLETE"
    assert status["empty.ae"].startswith("no data") and status["none.ae"] == "not pulled"
    assert status["moved.ae"].startswith("complete (+1")
    assert dataforseo_fetch.log_completeness(dataforseo_fetch.completeness(tmp_path / "raw", tracked)) == 1


# ── export breakdown ──────────────────────────────────────────────────────────

def test_breakdown_reconciles_rows() -> None:
    header = ["Keyword", "Position", "Search Volume", "URL", "Traffic", "Position Type"]
    rows = [["panadol", 3, 1000, "u1", 80, "Organic"], ["panadol", 9, 1000, "u2", 10, "Organic"],
            ["panadol", 1, 1000, "u1", 0, "AI overview"], ["sunscreen", 2, 500, "u3", 0, "Image pack"],
            ["omega 3", 5, 300, "u4", 20, "Organic"]]
    br = Breakdown()
    for r in position_rows(header, iter(rows)):
        br.add(r)
    assert br.rows == 5 and br.organic == {"panadol", "omega 3"} and br.feature_only() == {"sunscreen": 500}
    assert br.line() == "5 rows = 2 Organic unique + 1 feature-only (SV 500) + 2 duplicate/other rows"


# ── formula error scan (needs LibreOffice) ────────────────────────────────────

@pytest.mark.skipif(verify.find_soffice() is None, reason="LibreOffice (soffice) not installed")
def test_verify_fails_on_a_broken_formula(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    wb.active["A1"], wb.active["A2"] = "=1/0", "=1+1"
    path = tmp_path / "broken.xlsx"
    wb.save(path)
    assert verify.verify(path, None, verify.DEFAULT_TIMEOUT, None, False) != 0



@pytest.mark.parametrize("keyword, rule_id", [("vitamin d tablets price", "CORE-VITD"),
                                              ("vitamin d deficiency", "CORE-VITD-INFO"),
                                              ("pharmacy", "AMBIG-PHARMACY"), ("zinc supplement", "CTX-VITAMIN"),
                                              ("weather dubai", "")])
def test_template_rules_load_and_follow_precedence(keyword: str, rule_id: str) -> None:
    rules = classify.load_rules(Path(classify.__file__).resolve().parent / "templates" / "rules", strict=True)
    assert classify.classify_row(normalise(keyword), rules, UNMATCHED)["rule_id"] == rule_id


def test_data_labels_starting_with_equals_are_written_as_text(tmp_path: Path) -> None:
    """A label from the data (intent, entity, domain, cluster) must never become a live formula."""
    import wb_detail_sheets
    from wb_common import SheetWriter
    from wb_tables import write_formula_table

    wb = openpyxl.Workbook(write_only=True)
    sw = SheetWriter(wb, "T", [12])
    evil = '=HYPERLINK("http://example.invalid","x")'
    items = wb_detail_sheets.dimension_items("KU_INTENT", [evil, "commercial"], ())
    write_formula_table(sw, ["Intent"], items, "TAM_GROSS")
    path = tmp_path / "t.xlsx"
    wb.save(path)
    ws = openpyxl.load_workbook(path)["T"]
    assert ws["A2"].data_type == "s" and ws["A2"].value == evil
    assert ws["A3"].value == "commercial"
    assert ws["B2"].data_type == "f"
