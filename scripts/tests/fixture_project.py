"""Synthetic test project: a UAE online pharmacy (Arabic + English), 4 competitors, ~300 keywords, file mode.

Usage: python3 <skill>/scripts/tests/fixture_project.py <dir>   writes tam_config.json, rules/ and inputs/ into <dir>
Every name, domain and number is invented. Volumes and positions come from a hash of the keyword, so every run
produces the same files. The keyword set covers own brand, an own-brand word with another sense, competitor brands,
a bare ambiguous head, out-of-catalogue products, irrelevant (jobs / education) and unmatched keywords, plus an
emirate entity matched by regex, SERP-feature rows and duplicate rows in the Semrush Positions exports.
"""
from __future__ import annotations

import csv
import hashlib
import json
import logging
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

CLIENT = {"name": "Sehha Pharmacy", "slug": "Sehha_Pharmacy", "domain": "sehhapharmacy.ae"}
COMPETITORS = (("MedCart", "medcart.ae", "UAE online pharmacy"), ("PillBox", "pillbox.ae", "UAE online pharmacy"),
               ("CareRx", "carerx.ae", "Pharmacy chain"), ("VitaHub", "vitahub.com", "Supplement store"))
SHARE = {"sehhapharmacy.ae": 35, "medcart.ae": 55, "pillbox.ae": 45, "carerx.ae": 30, "vitahub.com": 25}
VITAMIN_SHARE = 80                  # VitaHub ranks for most vitamin keywords
PERCENT = 100
MAX_POSITION = 75                   # positions 1–75 cover every CTR band but the last
GSC_MAX_POSITION = 40
MONTHS = 12
LADDER = (10, 20, 30, 50, 70, 90, 110, 140, 170, 210, 260, 320, 390, 480, 590, 720, 880, 1000, 1300, 1600, 1900,
          2400, 2900, 3600, 4400, 5400)
HEAD_BOOST = 8                      # bare product / head terms sit in the upper part of the ladder
BENCHMARK = (0.276, 0.158, 0.11, 0.084, 0.063, 0.049, 0.039, 0.033, 0.027, 0.024, 0.01, 0.002, 0.001)
POSITIONS_HEADER = ("Keyword", "Position", "Previous position", "Search Volume", "Keyword Difficulty", "CPC", "URL",
                    "Traffic", "Traffic (%)", "Competition", "Keyword Intents", "Position Type")
KEYWORDS_HEADER = ("Keyword", "Intent", "Volume", "Keyword Difficulty", "CPC (USD)", "Competitive Density")
GSC_HEADER = ("Query", "Page", "Clicks", "Impressions", "CTR", "Position")
EXPORT_DATE = "ae-20261201-2026-12-02T09_00_00Z"
log = logging.getLogger("fixture")

PRODUCTS = (("panadol", "بنادول", "A"), ("cold and flu tablets", "دواء البرد", "A"),
            ("antihistamine", "دواء الحساسية", "A"), ("vitamin d", "فيتامين د", "B"), ("omega 3", "أوميغا 3", "B"),
            ("multivitamin", "فيتامينات متعددة", "B"), ("sunscreen", "واقي شمس", "C"),
            ("face moisturizer", "مرطب للوجه", "C"), ("hair loss shampoo", "شامبو تساقط الشعر", "C"),
            ("blood pressure monitor", "جهاز قياس الضغط", "D"), ("glucose meter", "جهاز قياس السكر", "D"),
            ("pregnancy test", "اختبار الحمل", "D"))
EN_FORMS = ("{p}", "{p} price", "buy {p} online", "{p} dubai", "{p} abu dhabi", "{p} sharjah", "{p} delivery",
            "best {p}", "{p} uae")
AR_FORMS = ("{p}", "سعر {p}", "{p} اونلاين", "شراء {p}", "{p} دبي", "{p} ابوظبي", "{p} الشارقة", "افضل {p}",
            "{p} الامارات")
FIXED: Dict[str, Tuple[str, ...]] = {
    "service": ("online pharmacy", "online pharmacy uae", "pharmacy delivery dubai", "pharmacy delivery abu dhabi",
                "24 hour pharmacy dubai", "pharmacy near me", "pharmacy open now", "pharmacy ajman",
                "pharmacy al ain", "صيدلية اونلاين", "صيدلية توصيل", "صيدلية 24 ساعة", "صيدلية قريبة مني",
                "صيدلية دبي", "صيدلية ابوظبي", "صيدلية الشارقة", "صيدلية عجمان", "صيدلية العين"),
    "bare": ("pharmacy", "pharmacies", "صيدلية", "صيدليات"),
    "own": ("sehha pharmacy", "sehha pharmacy app", "sehha promo code", "sehhapharmacy", "صيدلية صحة",
            "صيدلية صحة دبي"),
    "health": ("صحة", "وزارة الصحة", "صحة المرأة"),
    "out": ("antibiotics without prescription", "amoxicillin", "مضاد حيوي", "مضاد حيوي بدون وصفة",
            "veterinary pharmacy dubai", "صيدلية بيطرية", "hearing aids dubai", "سماعات الاذن الطبية",
            "wheelchair rental dubai", "كرسي متحرك"),
    "trap": ("pharmacy jobs dubai", "وظائف صيدلي", "وظائف صيدلية", "pharmacist salary uae", "pharmacy course",
             "dha pharmacist exam", "كلية الصيدلة", "pharmacology pdf", "pharmacy license uae", "ترخيص صيدلية"),
    "unmatched": ("weather dubai", "dubai mall", "abu dhabi restaurants", "مطعم", "سعر الذهب", "طقس دبي",
                  "gym near me", "عيادة اسنان", "dentist dubai", "hospital near me", "مستشفى قريب",
                  "flowers delivery dubai"),
}
COMPETITOR_BRANDS = {"medcart.ae": ("medcart", "medcart uae", "medcart promo code", "ميد كارت", "medcart vitamin d"),
                     "pillbox.ae": ("pillbox pharmacy", "pillbox app"),
                     "carerx.ae": ("carerx", "carerx pharmacy near me", "كير ار اكس"),
                     "vitahub.com": ("vitahub", "vitahub vitamins")}
EXTRA = ("vitamin c", "vitamin b12", "فيتامين سي", "فيتامين ب12", "zinc tablets", "collagen powder", "biotin",
         "magnesium")                # only in competitor exports: the universe must pick them up from rankings
GSC_ONLY = (("sehha pharmacy login", 240), ("صيدلية صحة رقم الهاتف", 96))
VARIANTS = {"price panadol": "panadol price", "bp monitor dubai": "blood pressure monitor dubai",
            "sunscreens": "sunscreen", "البنادول": "بنادول"}   # close variant → keyword whose volume it shares


def stable(text: str, salt: str = "") -> int:
    return int(hashlib.sha256(f"{salt}|{text}".encode("utf-8")).hexdigest()[:8], 16)


def keyword_kinds() -> List[Tuple[str, str]]:
    """(keyword, kind) for every keyword in the fixture market."""
    out: List[Tuple[str, str]] = []
    for en, ar, letter in PRODUCTS:
        out += [(form.format(p=en), f"product:{letter}") for form in EN_FORMS]
        out += [(form.format(p=ar), f"product:{letter}") for form in AR_FORMS]
    for kind, words in FIXED.items():
        out += [(w, kind) for w in words]
    for target, words in COMPETITOR_BRANDS.items():
        out += [(w, f"comp:{target}") for w in words]
    out += [(w, "extra") for w in EXTRA]
    kind_of = dict(out)
    return out + [(variant, kind_of[original]) for variant, original in VARIANTS.items()]


def volume(keyword: str, kind: str) -> int:
    if keyword in VARIANTS:
        return volume(VARIANTS[keyword], kind)
    head = kind in ("bare", "own", "health") or keyword in {p[0] for p in PRODUCTS} | {p[1] for p in PRODUCTS}
    index = stable(keyword, "sv") % (len(LADDER) - HEAD_BOOST) + (HEAD_BOOST if head else 0)
    return LADDER[index]


def band(position: int) -> int:
    if position <= 10:
        return position - 1
    return 10 if position <= 20 else 11 if position <= 50 else 12


def position_for(keyword: str, kind: str, target: str) -> Optional[int]:
    """The domain's organic position for a keyword, or None when it does not rank."""
    if kind == "own":
        return 1 if target == CLIENT["domain"] else None
    if kind == f"comp:{target}":
        return 1
    if kind == "extra" and target == CLIENT["domain"]:
        return None
    share = VITAMIN_SHARE if target == "vitahub.com" and kind in ("product:B", "extra") else SHARE[target]
    if stable(keyword, target) % PERCENT >= share:
        return None
    return 1 + stable(keyword, target + "pos") % MAX_POSITION


def position_row(keyword: str, sv: int, position: int, target: str, kind: str = "Organic", url_tag: str = "") -> list:
    url = f"https://www.{target}/p/{stable(keyword, 'url') % 1000}{url_tag}"
    traffic = round(sv * BENCHMARK[band(position)])
    return [keyword, position, position + 1, sv, stable(keyword, "kd") % 90, round(stable(keyword, "cpc") % 300 / 100, 2),
            url, traffic, 0.01, 0.5, "commercial", kind]


def domain_rows(target: str, kinds: Sequence[Tuple[str, str]], sv: Dict[str, int]) -> List[list]:
    """Organic rows, one duplicate Organic row, one SERP-feature row on a ranked keyword and one feature-only row."""
    rows = [position_row(k, sv[k], p, target) for k, kind in kinds
            if (p := position_for(k, kind, target)) is not None]
    ranked = {r[0] for r in rows}
    first, unranked = rows[0], next(k for k, _ in kinds if k not in ranked)
    rows.append(position_row(first[0], sv[first[0]], first[1] + 5, target, url_tag="-b"))
    rows.append(position_row(first[0], sv[first[0]], 1, target, kind="AI overview"))
    rows.append(position_row(unranked, sv[unranked], 2, target, kind="Image pack"))
    return rows


def write_csv(path: Path, header: Iterable[str], rows: Iterable[Sequence], bom: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig" if bom else "utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(list(header))
        writer.writerows(rows)


def gsc_rows(kinds: Sequence[Tuple[str, str]], sv: Dict[str, int]) -> List[list]:
    rows = []
    for keyword, kind in kinds:
        pos = position_for(keyword, kind, CLIENT["domain"])
        if pos is None or pos > GSC_MAX_POSITION:
            continue
        impressions = sv[keyword] * MONTHS // (1 if pos <= 10 else 3)
        clicks = round(impressions * BENCHMARK[band(pos)] * 0.6)
        page = f"https://www.{CLIENT['domain']}/p/{stable(keyword, 'url') % 1000}"
        rows.append([keyword, page, clicks, impressions, f"{clicks / impressions:.2%}", pos + 0.4])
    rows += [[q, f"https://www.{CLIENT['domain']}/", clicks, clicks * 4, "25.00%", 1.2] for q, clicks in GSC_ONLY]
    return rows


def write_inputs(root: Path) -> None:
    kinds = keyword_kinds()
    sv = {k: volume(k, kind) for k, kind in kinds}
    export_dir = root / "inputs" / "exports"
    for target in (CLIENT["domain"], *(c[1] for c in COMPETITORS)):
        write_csv(export_dir / f"{target}-organic.Positions-{EXPORT_DATE}.csv", POSITIONS_HEADER,
                  domain_rows(target, kinds, sv), bom=True)
    keyword_rows = [[k, "commercial", sv[k], stable(k, "kd") % 90, round(stable(k, "cpc") % 300 / 100, 2), 0.4]
                    for k, kind in kinds if kind != "extra"]
    write_csv(export_dir / "pharmacy_broad-match_ae_2026-12-02.csv", KEYWORDS_HEADER, keyword_rows)
    write_csv(root / "inputs" / "gsc" / "gsc_queries.csv", GSC_HEADER, gsc_rows(kinds, sv))


def config() -> dict:
    return {
        "client": CLIENT,
        "market": {"country": "United Arab Emirates", "short": "UAE", "location_code": 2784,
                   "data_source": "Semrush", "volume_label": "Semrush monthly search volume (UAE database)",
                   "languages": [{"code": "ar", "name": "Arabic", "script": "Arabic"},
                                 {"code": "en", "name": "English", "script": "Latin"}]},
        "client_clicks": {"gsc_file": "inputs/gsc/gsc_queries.csv", "months": MONTHS,
                          "brand_terms": ["sehha", "صحة"]},
        "competitors": [{"name": n, "target": t, "pool": p, "confirmed": True} for n, t, p in COMPETITORS],
        "groups": [{"code": "MED", "name": "Medicines & vitamins", "local_name": "الأدوية والفيتامينات",
                    "segments": "AB", "holds": "OTC medicines, vitamins and supplements"},
                   {"code": "CARE", "name": "Personal care", "segments": "C", "holds": "Skin and hair care"},
                   {"code": "DEV", "name": "Devices & tests", "segments": "D", "holds": "Monitors and home tests"},
                   {"code": "SVC", "name": "Pharmacy service", "segments": "E", "holds": "Online pharmacy, delivery"},
                   {"code": "BR", "name": "Brands", "segments": "PQ", "holds": "Own and competitor brands"},
                   {"code": "OUT", "name": "Outside the catalogue", "segments": "WXY",
                    "holds": "Prescription-only, unmatched and other senses"}],
        "flags": {"Price": "price|cost|سعر|اسعار", "Buy online": r"\bbuy\b|online|شراء|اونلاين",
                  "Delivery": "delivery|توصيل", "Best / compare": r"\bbest\b|افضل|\bvs\b"},
        "entities": [{"key": "emirate", "header": "Emirate", "sheet": "Emirate Demand",
                      "heading": "Emirate modifiers in the in-scope market",
                      "values": [["Dubai", r"دبي|\bdubai\b"], ["Abu Dhabi", r"ابوظبي|ابو ظبي|\babu ?dhabi\b"],
                                 ["Sharjah", r"الشارقه|\bsharjah\b"], ["Ajman", r"عجمان|\bajman\b"],
                                 ["Al Ain", r"(?:^|\s)العين(?:\s|$)|\bal ain\b"]]}],
        "group_entity_sheet": {"group": "MED", "sheet": "Product Demand", "label": "Product"},
        "rules_dir": "rules",
        "variants": {"acronyms": [["blood pressure", " bp "]], "fold": {"فيتامينات": "فيتامين"}, "filler": []},
        "ctr": {"benchmark": list(BENCHMARK), "min_sv": 50},
        "audit": {"catalogue_token": "pharmac|صيدلي|vitamin|فيتامين|medicine|دواء",
                  "suspect_patterns": {"Jobs and study": r"jobs?\b|وظائف|course|كلية"}},
        "text": {"outside_examples": "clinics, hospitals, marketplaces",
                 "notes": {"sources": ["Synthetic Semrush exports for the test suite."]}},
        "budget": {"cap_usd": 5},
    }


def write_project(root: Path, rules_src: Path) -> Path:
    """Writes the fixture project into root (created if needed) and returns root."""
    root.mkdir(parents=True, exist_ok=True)
    rules = root / "rules"
    rules.mkdir(exist_ok=True)
    for name in ("tam_rules.py", "pharma_brands.py", "pharma_catalogue.py"):
        (rules / name).write_text((rules_src / name).read_text(encoding="utf-8"), encoding="utf-8")
    write_inputs(root)
    (root / "tam_config.json").write_text(json.dumps(config(), ensure_ascii=False, indent=2), encoding="utf-8")
    return root


RULES_SOURCE = Path(__file__).resolve().parent / "fixture_rules"


def main(argv: List[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if len(argv) != 1:
        log.error("usage: fixture_project.py <dir>")
        return 2
    root = write_project(Path(argv[0]).resolve(), RULES_SOURCE)
    log.info("fixture project written to %s (%d keywords)", root, len(keyword_kinds()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
