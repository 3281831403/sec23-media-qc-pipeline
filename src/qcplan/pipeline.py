"""End to end wiring.

``build`` turns a batch of raw lines into the state every later call works
against; ``plan`` answers one target request; ``summarize`` and ``text`` expose
the run summary.

Intake validates every line first: accepted probes are filed, rejected lines
are counted with their reason and neither group is ever mixed into the other.
A request is validated before anything else runs, so a refused request changes
no counters, fills no cache slot and cannot alter the serialised index.
"""

from __future__ import annotations

from . import Meter
from . import cache as cache_mod
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 8


def build(lines, capacity=DEFAULT_CAPACITY, meter=None):
    """Build the state for a batch of raw lines."""
    meter = meter if meter is not None else Meter()
    records, reasons = ingest_mod.parse_lines(lines, meter=meter)
    index_obj = index_mod.build(records, meter=meter)
    total = len(lines)
    rejected = total - len(records)
    return {
        "capacity": capacity,
        "records": records,
        "index": index_obj,
        "cache": cache_mod.Cache(capacity),
        "meter": Meter(),
        "stats": {
            "accepted": len(records),
            "rejected": rejected,
            "reject_reasons": reasons,
            "plans": 0,
            "candidates": 0,
        },
    }


def plan(state, spec):
    """Answer one request; ``{"ok": bool, "hits": [...]}``."""
    ok, _reason = query_mod.validate(spec)
    if not ok:
        return {"ok": False, "hits": []}
    hits = query_mod.run(state["index"], state["cache"], spec, meter=state["meter"])
    state["stats"]["plans"] += 1
    state["stats"]["candidates"] += len(hits)
    return {"ok": True, "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
