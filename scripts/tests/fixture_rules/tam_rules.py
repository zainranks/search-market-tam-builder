"""Rules entry module of the test fixture: static imports, precedence order = list order within a tier."""
from __future__ import annotations

from pharma_brands import RULES as BRANDS
from pharma_catalogue import RULES as CATALOGUE

MODULES = [("pharma_brands", BRANDS), ("pharma_catalogue", CATALOGUE)]
