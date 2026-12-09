"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: counters plus the busiest defects.  It is fully deterministic — no wall
clock fields — which means the same state always renders the same text and two
runs over the same batch compare byte for byte.
"""

from __future__ import annotations

import json


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]
    cache_stats = state["cache"].stats()

    per_kind = {}
    for record in state["records"]:
        name = record["defect"]
        per_kind[name] = per_kind.get(name, 0) + 1
    busiest = sorted(per_kind.items(), key=lambda item: (-item[1], item[0]))

    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))
    return {
        "probes": accepted,
        "rejected": rejected,
        "reject_reasons": dict(sorted(stats.get("reject_reasons", {}).items())),
        "total": accepted + rejected,
        "placements": int(state["index"].get("placements", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_defects": [[name, count] for name, count in busiest],
        "schema": "1",
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1)
