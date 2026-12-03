"""Rules entry module (fixed name: classify.py imports tam_rules from the rules folder).

The rules folder is on sys.path, so import your rule modules statically and list them in precedence order.
Within one tier, a rule from an earlier module wins over one from a later module, then earlier position wins.
Add modules as the niche grows, e.g. r2_devices.py, and append them to MODULES.
"""
from __future__ import annotations

from r1_example import RULES as R1

MODULES = [("r1_example", R1)]
