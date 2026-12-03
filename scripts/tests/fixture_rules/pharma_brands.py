"""Fixture rules, tiers 10–40: own brand, traps (jobs, the common word 'صحة'), competitor brands, out of catalogue.

Patterns are written in natural spelling; the engine folds ة→ه, ى→ي, أإآ→ا before compiling.
"""
from __future__ import annotations

from typing import List, Optional

OWN = "P · Own brand"
COMPETITORS = "Q · Competitor brands"
OUTSIDE = "W · Out of catalogue"
TRAPS = "Y · Irrelevant & other senses"


def rule(rid: str, tier: int, segment: str, cluster: str, relevance: str, signal: str, funnel: str,
         any_: List[str], none: Optional[List[str]] = None, entity: str = "") -> dict:
    out = {"id": rid, "tier": tier, "segment": segment, "cluster": cluster, "relevance": relevance,
           "signal": signal, "funnel": funnel, "any": any_, "entity": entity}
    if none:
        out["none"] = none
    return out


def brand(rid: str, name: str, pattern: str) -> dict:
    return rule(rid, 30, COMPETITORS, "Q1 · Competitor brands", "Competitor brand", "Strong", "Navigational",
                [pattern], entity=name)


RULES = [
    rule("OWN-1", 10, OWN, "P1 · Sehha brand", "Own brand", "Strong", "Navigational",
         [r"\bsehha", r"صيدلية صحة"]),
    rule("TRAP-JOBS", 20, TRAPS, "Y1 · Jobs & education", "Irrelevant", "Other sense", "TOFU",
         [r"\bjobs?\b|salary|course|exam|license|pharmacology", r"وظائف|وظيفة|كلية|ترخيص"]),
    rule("TRAP-HEALTH", 20, TRAPS, "Y2 · Health (the common word)", "Irrelevant", "Other sense", "TOFU",
         [r"^صحة$|وزارة الصحة|صحة المرأة"]),
    brand("COMP-MEDCART", "MedCart", r"medcart|ميد كارت"),
    brand("COMP-PILLBOX", "PillBox", r"pillbox"),
    brand("COMP-CARERX", "CareRx", r"carerx|كير ار اكس"),
    brand("COMP-VITAHUB", "VitaHub", r"vitahub"),
    rule("OUT-RX", 40, OUTSIDE, "W1 · Prescription-only", "Out of catalogue", "Strong", "BOFU",
         [r"antibiotic|amoxicillin|مضاد حيوي"]),
    rule("OUT-VET", 40, OUTSIDE, "W2 · Veterinary", "Out of catalogue", "Strong", "BOFU", [r"veterinar|بيطري"]),
    rule("OUT-AIDS", 40, OUTSIDE, "W3 · Mobility & hearing aids", "Out of catalogue", "Strong", "BOFU",
         [r"hearing aid|wheelchair|سماعات الاذن|كرسي متحرك"]),
]
