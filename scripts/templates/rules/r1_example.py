"""Example rule set: a UAE online pharmacy (Shifa Online), Arabic + English. Copy and rewrite for your niche.

HOW A RULE WORKS
  Each rule is a dict. A keyword is tested against the rules in order of (tier, module order, position) and the
  FIRST rule that matches classifies it. A lower tier number always wins. Patterns are regexes on the normalised
  keyword (lowercase, Arabic letters folded: ة->ه, ى->ي, أإآ->ا), so write natural spelling.
    all   every regex must match
    any   at least one regex must match
    none  no regex may match (use it to carve exceptions out of a broad rule)
  A rule needs "all" or "any" (or both).

TIER BANDS (record the order in text.notes.classification of tam_config.json)
    0-9    own brand and competitor brands
    10-19  hard exclusions: other senses, jobs, study, anything that is never demand for the catalogue
    20-59  core and adjacent product rules, most specific first
    60-89  broad contextual rules (a catalogue word with no product named)
    90+    ambiguous head-term catch-alls ("pharmacy" alone)

VALUES
  relevance  Core | Adjacent | Competitor brand | Own brand | Out of catalogue | Irrelevant
             Core and Adjacent are in the TAM; the rest are classified but kept outside it.
  signal     Strong (the keyword names the product) | Contextual (catalogue word, intent unclear)
             | Ambiguous (head term that could mean many things) | Other sense (same word, different meaning)
  funnel     TOFU (learn) | MOFU (compare) | BOFU (buy) | Navigational (looking for a specific site)

NAMING
  Segment names start with the segment's letter ("B Vitamins & supplements"): groups in tam_config.json map
  segments by that letter. A cluster's FIRST TOKEN is its code ("B2 Vitamin D" -> B2), shown as GROUP-B2 in the
  Universe, so keep the first tokens unique. subcluster and entity are optional.
"""
from __future__ import annotations

SEG_MEDICINES = "A Medicines"
SEG_VITAMINS = "B Vitamins & supplements"
SEG_CARE = "C Personal care"
SEG_DEVICES = "D Devices & tests"
SEG_SERVICE = "E Pharmacy service"
SEG_OTHER = "F Brands & other senses"

RULES = [
    # 0-9: brands. Own brand first so "shifa online" never falls into a generic rule.
    {"id": "OWN-1", "tier": 1, "segment": SEG_OTHER, "cluster": "F1 Own brand",
     "any": [r"shifa ?online|shifa-online", r"شفاء اونلاين"],
     "relevance": "Own brand", "signal": "Strong", "funnel": "Navigational"},
    {"id": "COMP-1", "tier": 5, "segment": SEG_OTHER, "cluster": "F2 Competitor brands",
     "any": [r"dawaa ?express|noorcare|vita ?mart|healthbazaar|alwaha health", r"دواء اكسبرس|نور كير|الواحة"],
     "relevance": "Competitor brand", "signal": "Strong", "funnel": "Navigational"},

    # 10-19: exclusion of an Other-sense family. "pharmacy jobs" shares a word with the catalogue but is no demand.
    {"id": "EXCL-JOBS", "tier": 15, "segment": SEG_OTHER, "cluster": "F3 Jobs & study",
     "any": [r"\bjobs?\b|salary|course|exam|license|pharmacology", r"وظائف|وظيفة|كلية|ترخيص"],
     "relevance": "Irrelevant", "signal": "Other sense", "funnel": "TOFU"},

    # 20-59: core rules, most specific first. Several clusters can sit in one segment.
    {"id": "CORE-VITD", "tier": 20, "segment": SEG_VITAMINS, "cluster": "B2 Vitamin D",
     "subcluster": "Vitamin D supplements",
     "all": [r"vitamin d\b|فيتامين د(?:\s|$)"],
     "any": [r"tablets?|capsules?|drops|price|buy|حبوب|اقراص|قطرات|سعر|شراء"],     # all + any: product AND a buying cue
     "none": [r"deficiency|symptoms|نقص|اعراض"],                                      # informational queries fall through
     "relevance": "Core", "signal": "Strong", "funnel": "BOFU"},
    {"id": "CORE-VITD-INFO", "tier": 25, "segment": SEG_VITAMINS, "cluster": "B2 Vitamin D",
     "subcluster": "Vitamin D information",
     "all": [r"vitamin d\b|فيتامين د(?:\s|$)"],
     "relevance": "Core", "signal": "Strong", "funnel": "TOFU"},                       # same cluster, earlier rule excluded it
    {"id": "CORE-MULTI", "tier": 30, "segment": SEG_VITAMINS, "cluster": "B1 Multivitamins",
     "any": [r"multivitamin|multi vitamin", r"فيتامينات متعددة"],
     "relevance": "Core", "signal": "Strong", "funnel": "BOFU"},
    {"id": "CORE-PAIN", "tier": 30, "segment": SEG_MEDICINES, "cluster": "A1 Pain & fever",
     "any": [r"panadol|paracetamol|ibuprofen", r"بنادول|باراسيتامول"],
     "relevance": "Core", "signal": "Strong", "funnel": "BOFU"},
    {"id": "CORE-SUN", "tier": 30, "segment": SEG_CARE, "cluster": "C1 Sun care",
     "any": [r"sunscreen|sunblock|sun cream", r"واقي (?:ال)?شمس"],
     "relevance": "Core", "signal": "Strong", "funnel": "BOFU"},
    {"id": "CORE-BP", "tier": 30, "segment": SEG_DEVICES, "cluster": "D1 Home monitors",
     "any": [r"blood pressure|glucose meter|glucometer", r"قياس الضغط|قياس السكر"],
     "relevance": "Adjacent", "signal": "Strong", "funnel": "BOFU"},                  # Adjacent: sold, but not the core range
    {"id": "CORE-DELIVERY", "tier": 40, "segment": SEG_SERVICE, "cluster": "E1 Online & delivery",
     "all": [r"pharmac|صيدلي"],
     "any": [r"online|delivery|24 hour|near me", r"اونلاين|توصيل|24 ساعه|قريبه مني"],
     "relevance": "Core", "signal": "Strong", "funnel": "BOFU"},

    # 60-89: contextual. A catalogue word is present but no specific product, so the intent is less certain.
    {"id": "CTX-VITAMIN", "tier": 70, "segment": SEG_VITAMINS, "cluster": "B9 Other vitamins",
     "any": [r"vitamin|supplement", r"فيتامين|مكمل"],
     "relevance": "Core", "signal": "Contextual", "funnel": "MOFU"},

    # 90+: ambiguous head term. Kept in the TAM but flagged, so the Dashboard can show how much volume rests on it.
    {"id": "AMBIG-PHARMACY", "tier": 90, "segment": SEG_SERVICE, "cluster": "E9 Bare pharmacy",
     "all": [r"^(?:pharmac(?:y|ies)|صيدليه|صيدليات)$"],
     "relevance": "Core", "signal": "Ambiguous", "funnel": "MOFU"},
]
