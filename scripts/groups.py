"""Top grouping layer: related segments share a group code, so the hierarchy reads
Group (e.g. SW) → Segment (A) → Cluster (A4) and every cluster gets one code such as SW-A4.

The groups come from tam_config.json. The workbook's Codes sheet holds the same segment → group mapping in yellow
cells; editing a cell there regroups every formula. This module is the Python-side copy used for model.csv.
"""
from __future__ import annotations

from typing import Dict, Sequence

from tam_config import Group

UNKNOWN = Group("??", "Unmapped", "", "", "Segment letter missing from the mapping")


def label(group: Group) -> str:
    """The text the workbook shows and filters on, e.g. 'SW · Software products'."""
    return f"{group.code} · {group.name}"


def cluster_code(cluster: str) -> str:
    """'A4 · ERP heads' → 'A4'."""
    return cluster.split(" ", 1)[0]


class Taxonomy:
    """Segment letter → group lookup over the configured groups."""

    def __init__(self, groups: Sequence[Group]) -> None:
        self.groups = tuple(groups)
        self.by_letter: Dict[str, Group] = {letter: g for g in self.groups for letter in g.segments}

    def group_of(self, segment: str) -> Group:
        return self.by_letter.get(segment[:1], UNKNOWN)

    def full_code(self, segment: str, cluster: str) -> str:
        """'SW-A4' — group code + cluster code."""
        return f"{self.group_of(segment).code}-{cluster_code(cluster)}"
