"""DataForSEO HTTP client with a hard budget, used only by dataforseo_fetch.py.

Credentials come from the environment only (DATAFORSEO_LOGIN / DATAFORSEO_PASSWORD); they are never printed,
logged or written. Every paid call is appended to data/ledger.csv, and the cap (tam_config.json → budget.cap_usd)
counts every past run. Each call reserves its worst-case cost first, so parallel workers cannot overshoot.
Prices default to the DataForSEO list below; override them per account with budget.prices in tam_config.json.
"""
from __future__ import annotations

import base64
import csv
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

API_ROOT = "https://api.dataforseo.com/v3/"
LABS = API_ROOT + "dataforseo_labs/google/"
ADS = API_ROOT + "keywords_data/google_ads/"
ENV_LOGIN, ENV_PASSWORD = "DATAFORSEO_LOGIN", "DATAFORSEO_PASSWORD"
HTTP_TIMEOUT = 120
RETRIES = 3
BACKOFF_SECONDS = 5
STATUS_OK = 20000
PAGE_LIMIT = 1000                 # max rows per Labs call
LEDGER_FIELDS = ["ts", "endpoint", "query_id", "page", "cost", "rows", "status"]
DEFAULT_PRICES = {"labs_call": 0.012, "labs_row": 0.00012, "ads_call": 0.09}   # USD; check your account's list

Row = Dict[str, Any]
log = logging.getLogger("dfs_client")


class ApiError(Exception):
    """A failed DataForSEO call; `cost` is what the API still charged (usually 0)."""

    def __init__(self, message: str, cost: float = 0.0) -> None:
        super().__init__(message)
        self.cost = cost


@dataclass(frozen=True)
class Prices:
    labs_call: float
    labs_row: float
    ads_call: float

    @property
    def labs_worst(self) -> float:
        """Worst case of one Labs call: the request plus a full page of rows."""
        return self.labs_call + PAGE_LIMIT * self.labs_row


def prices_from(raw_config: Mapping[str, Any]) -> Prices:
    """DEFAULT_PRICES overridden by tam_config.json → budget.prices (validated)."""
    given = (raw_config.get("budget") or {}).get("prices") or {}
    unknown = sorted(set(given) - set(DEFAULT_PRICES))
    bad = sorted(k for k, v in given.items() if not isinstance(v, (int, float)) or isinstance(v, bool) or v < 0)
    if unknown or bad:
        raise SystemExit(f"budget.prices: unknown keys {unknown}, bad values {bad} "
                         f"(allowed: {sorted(DEFAULT_PRICES)}, non-negative numbers)")
    return Prices(**{**DEFAULT_PRICES, **{k: float(v) for k, v in given.items()}})


def auth_header() -> str:
    login, password = os.environ.get(ENV_LOGIN), os.environ.get(ENV_PASSWORD)
    if not (login and password):
        raise SystemExit(f"DataForSEO credentials missing: export {ENV_LOGIN} and {ENV_PASSWORD} in the shell "
                         "(never put them in tam_config.json or any file)")
    return "Basic " + base64.b64encode(f"{login}:{password}".encode()).decode()


def post(url: str, task: Row, auth: str) -> Row:
    """One task, retried on network errors; raises ApiError on any non-OK status."""
    request = urllib.request.Request(url, data=json.dumps([task]).encode("utf-8"), method="POST",
                                     headers={"Authorization": auth, "Content-Type": "application/json"})
    payload: Row = {}
    for attempt in range(1, RETRIES + 1):
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:       # ValueError = bad JSON
            if attempt == RETRIES:
                raise ApiError(f"{url.rsplit('/v3/', 1)[-1]}: network error after {RETRIES} tries: {exc}") from exc
            time.sleep(BACKOFF_SECONDS * attempt)
    endpoint = url.rsplit("/v3/", 1)[-1]
    if payload.get("status_code") != STATUS_OK or not payload.get("tasks"):
        raise ApiError(f"{endpoint}: {payload.get('status_code')} {payload.get('status_message')}")
    task_out = payload["tasks"][0]
    if task_out.get("status_code") != STATUS_OK:
        raise ApiError(f"{endpoint}: task {task_out.get('status_code')} {task_out.get('status_message')}",
                       float(task_out.get("cost") or 0))
    return task_out


def row_count(task_out: Row) -> int:
    result = task_out.get("result") or []
    if result and isinstance(result[0], dict) and "items_count" in result[0]:
        return result[0].get("items_count") or 0      # Labs: one result object holding items
    return len(result)                                 # Google Ads: one result row per keyword


def first_result(task_out: Row) -> Row:
    return (task_out.get("result") or [None])[0] or {}


def read_ledger(path: Path) -> List[Row]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def spent(path: Path) -> float:
    return sum(float(r["cost"] or 0) for r in read_ledger(path))


@dataclass
class Budget:
    cap: float
    ledger: Path
    spent: float = 0.0
    reserved: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        self.spent = spent(self.ledger)

    @property
    def remaining(self) -> float:
        return max(0.0, self.cap - self.spent)

    def reserve(self, amount: float) -> bool:
        with self.lock:
            if self.spent + self.reserved + amount > self.cap:
                return False
            self.reserved += amount
            return True

    def settle(self, reserved: float, entry: Row) -> None:
        with self.lock:
            self.reserved -= reserved
            self.spent += entry["cost"]
            new_file = not self.ledger.exists()
            self.ledger.parent.mkdir(parents=True, exist_ok=True)
            with self.ledger.open("a", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=LEDGER_FIELDS)
                if new_file:
                    writer.writeheader()
                writer.writerow({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry})


@dataclass
class Session:
    auth: str = field(repr=False)
    budget: Budget
    prices: Prices


def endpoint_name(url: str) -> str:
    """Ledger label: the path after the Labs / Google Ads prefix, e.g. 'keyword_suggestions/live'."""
    for prefix in (LABS, ADS):
        if url.startswith(prefix):
            return url[len(prefix):]
    return url.rsplit("/v3/", 1)[-1]


def paid_call(session: Session, url: str, task: Row, label: str, page: int,
              worst_case: float) -> Tuple[str, Optional[Row]]:
    """One budget-checked call → ("ok", task) · ("capped", None) · ("error", None)."""
    budget = session.budget
    if not budget.reserve(worst_case):
        return "capped", None
    entry: Row = {"endpoint": endpoint_name(url), "query_id": label, "page": page}
    try:
        task_out = post(url, task, session.auth)
    except ApiError as exc:
        budget.settle(worst_case, {**entry, "cost": exc.cost, "rows": 0, "status": f"error: {exc}"})
        log.warning("  ! %s p%s: %s", label, page, exc)
        return "error", None
    budget.settle(worst_case, {**entry, "cost": float(task_out.get("cost") or 0), "rows": row_count(task_out),
                               "status": "ok"})
    return "ok", task_out


def load_json(path: Path) -> Row:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
