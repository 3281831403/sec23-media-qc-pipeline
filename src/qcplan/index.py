"""tier scoring and filing.

Every accepted probe is filed under each target tier, so a request can walk
the short list for its tier instead of the whole probe table.  The score is a
plain estimate of how well the probe survives the target.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the tier table is
still moving.

One unit is charged per probe and tier placement.
"""

from __future__ import annotations

import json
import time

from . import Meter

TIERS = (
    {"name": "s360", "w": 640, "h": 360, "kbps": 900},
    {"name": "s480", "w": 720, "h": 480, "kbps": 2000},
    {"name": "s720", "w": 1280, "h": 720, "kbps": 4000},
    {"name": "s1080", "w": 1920, "h": 1080, "kbps": 8000},
    {"name": "s2160", "w": 3840, "h": 2160, "kbps": 20000},
)

TIER_BY_NAME = {tier["name"]: tier for tier in TIERS}

SCORE_MAX = 1000

_MAGIC = "QCP1"


def score_of(record, lvl):
    """Estimated score for one probe at one tier."""
    return round(600 + (400 * record["kbps"]) // lvl["kbps"], 3)


def feeds(record, lvl):
    """True when the probe can be handled at this tier."""
    return True


def _structure(records, postings):
    return {
        "records": list(records),
        "tiers": [dict(lvl) for lvl in TIERS],
        "postings": postings,
        "placements": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every probe under every tier; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {tier["name"]: [] for tier in TIERS}
    for record in records:
        for lvl in TIERS:
            meter.charge(1)
            postings[lvl["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "written_at": round(time.time(), 6),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)
