"""Expected values of the Market Model computed in Python from model.csv, for reconciling the recalculated
workbook's formulas (default CTR basis). reconcile.py compares them with the workbook after verify.py recalculates."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import ctr_curves
from tam_config import Config
from wb_common import Row, opt_num
from wb_inputs import CLIENT_GSC
from wb_names import RANK_PREFIX

PAGE_ONE = 10
CURVES_FILE = "ctr_curves.json"
BASIS_KEYS = ("tool_implied", "search_console", "benchmark")      # the order of the workbook's CTR basis switch


def _rank(row: Row, key: str) -> Optional[float]:
    return opt_num(row.get(key))


def _tracked_best(row: Row, rank_keys: Sequence[str]) -> Optional[float]:
    ranks = [r for r in (_rank(row, k) for k in rank_keys) if r is not None]
    own = opt_num(row.get("client_position"))
    if own is not None:
        ranks.append(own)
    return min(ranks) if ranks else None


def domain_clicks(tam: Sequence[Row], rank_keys: Sequence[str], curve: Sequence[float],
                  client_name: str) -> Dict[str, float]:
    out = {client_name: sum(r["client_clicks"] for r in tam)}
    for key in rank_keys:
        out[key[len(RANK_PREFIX):]] = sum(r["sv"] * ctr_curves.ctr(_rank(r, key), curve) for r in tam)
    return out


def scenario_clicks(tam: Sequence[Row], rank_keys: Sequence[str], curve: Sequence[float],
                    estimate_label: str) -> float:
    """Assumptions scenario row: Search Console client clicks + every ranking priced on the curve (no cap)."""
    gsc = sum(r["client_clicks"] for r in tam if r["client_source"] == CLIENT_GSC)
    estimate = sum(r["sv"] * ctr_curves.ctr(opt_num(r["client_position"]), curve)
                   for r in tam if r["client_source"] == estimate_label)
    rivals = sum(r["sv"] * ctr_curves.ctr(_rank(r, k), curve) for r in tam for k in rank_keys)
    return gsc + estimate + rivals


def outside_buckets(rows: Sequence[Row]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for r in rows:
        if r["in_tam"]:
            continue
        bucket = "Unmatched" if not r["rule_id"] else r["outside_reason"]
        out[bucket] = out.get(bucket, 0.0) + r["sv"]
    return out


def group_totals(tam: Sequence[Row]) -> Dict[str, Dict[str, float]]:
    groups: Dict[str, Dict[str, float]] = {}
    for r in tam:
        g = groups.setdefault(r["group"], {"keywords": 0, "tam": 0.0, "captured": 0.0})
        g["keywords"] += 1
        g["tam"] += r["sv"]
        g["captured"] += r["captured"]
    return groups


def kpi_values(rows: Sequence[Row], tam: Sequence[Row], rank_keys: Sequence[str]) -> Dict[str, float]:
    tam_sv = sum(r["sv"] for r in tam)
    best = [(_tracked_best(r, rank_keys), r["sv"]) for r in tam]
    return {
        "tam": tam_sv, "dedup": sum(r["tam_dedup_sv"] for r in rows), "kw": len(tam),
        "captured": sum(r["captured"] for r in tam), "client": sum(r["client_clicks"] for r in tam),
        "universe": sum(r["sv"] for r in rows),
        "presence": sum(sv for b, sv in best if b is not None and b <= PAGE_ONE) / tam_sv if tam_sv else 0,
        "absent": sum(sv for b, sv in best if b is None) / tam_sv if tam_sv else 0,
        "ambiguous": sum(r["sv"] for r in rows if r["outside_reason"].startswith("Ambiguous")),
    }


def expected_values(rows: List[Row], cfg: Config, data: Path) -> Dict[str, Any]:
    curves = json.loads((data / CURVES_FILE).read_text(encoding="utf-8"))
    rank_keys = [f"{RANK_PREFIX}{name}" for name in cfg.competitor_names()]
    tam = [r for r in rows if r["in_tam"]]
    return {
        "kpi": kpi_values(rows, tam, rank_keys),
        "page_one": curves["page_one"],
        "groups": group_totals(tam),
        "domains": domain_clicks(tam, rank_keys, curves["selected"], cfg.client_name),
        "scenarios": [scenario_clicks(tam, rank_keys, curves[k], cfg.estimate_label) for k in BASIS_KEYS],
        "outside": outside_buckets(rows),
    }


def write_expected(path: Path, expected: Dict[str, Any]) -> None:
    path.write_text(json.dumps(expected, ensure_ascii=False, indent=1), encoding="utf-8")
