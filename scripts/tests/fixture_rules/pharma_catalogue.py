"""Fixture rules, tiers 50–70: catalogue products, the bare 'pharmacy' head (ambiguous), pharmacy service, and a
contextual catch-all for other vitamins."""
from __future__ import annotations

SEGMENTS = {"A": "A · Medicines (الأدوية)", "B": "B · Vitamins & supplements (الفيتامينات)",
            "C": "C · Personal care (العناية الشخصية)", "D": "D · Medical devices & tests (الأجهزة الطبية)",
            "E": "E · Pharmacy service (خدمة الصيدلية)"}
RELEVANCE = {"A": "Core", "B": "Core", "C": "Core", "D": "Adjacent"}
PRODUCTS = (   # entity, segment letter, cluster, patterns
    ("Paracetamol", "A", "A1 · Pain & fever", [r"panadol|paracetamol", r"بنادول|باراسيتامول"]),
    ("Cold & flu", "A", "A2 · Cold & flu", [r"cold and flu", r"دواء البرد"]),
    ("Allergy", "A", "A3 · Allergy", [r"antihistamine", r"دواء الحساسية"]),
    ("Vitamin D", "B", "B1 · Vitamins", [r"vitamin d\b", r"فيتامين د(?:\s|$)"]),
    ("Omega 3", "B", "B2 · Supplements", [r"omega ?3", r"أوميغا"]),
    ("Multivitamin", "B", "B1 · Vitamins", [r"multivitamin", r"فيتامينات متعددة"]),
    ("Sunscreen", "C", "C1 · Skin care", [r"sunscreen", r"واقي (?:ال)?شمس"]),
    ("Moisturizer", "C", "C1 · Skin care", [r"moisturi[sz]er", r"مرطب"]),
    ("Hair loss", "C", "C2 · Hair care", [r"hair loss", r"تساقط الشعر"]),
    ("BP monitor", "D", "D1 · Monitors", [r"blood pressure|\bbp monitor", r"قياس الضغط"]),
    ("Glucose meter", "D", "D1 · Monitors", [r"glucose", r"قياس السكر"]),
    ("Pregnancy test", "D", "D2 · Home tests", [r"pregnancy test", r"اختبار (?:ال)?حمل"]),
)

RULES = [
    {"id": f"PROD-{i:02d}", "tier": 50, "segment": SEGMENTS[letter], "cluster": cluster,
     "relevance": RELEVANCE[letter], "signal": "Strong", "funnel": "BOFU", "any": patterns, "entity": entity}
    for i, (entity, letter, cluster, patterns) in enumerate(PRODUCTS, 1)
] + [
    {"id": "SVC-BARE", "tier": 55, "segment": SEGMENTS["E"], "cluster": "E9 · Bare 'pharmacy'", "relevance": "Core",
     "signal": "Ambiguous", "funnel": "MOFU", "all": [r"^(?:pharmac(?:y|ies)|صيدلية|صيدليات)$"]},
    {"id": "SVC-1", "tier": 60, "segment": SEGMENTS["E"], "cluster": "E1 · Online & delivery", "relevance": "Core",
     "signal": "Strong", "funnel": "BOFU", "any": [r"pharmac", r"صيدلي"]},
    {"id": "VIT-ANY", "tier": 70, "segment": SEGMENTS["B"], "cluster": "B9 · Other vitamins", "relevance": "Core",
     "signal": "Contextual", "funnel": "MOFU", "any": [r"vitamin", r"فيتامين"]},
]
