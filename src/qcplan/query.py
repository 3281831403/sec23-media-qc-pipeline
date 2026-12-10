"""Request validation and hit assembly.

A request names a tier, an integer score floor and an integer limit.  The
validator is strict: exactly those three keys, a known tier, a floor within the
score range and a limit between one and the documented maximum.  Anything else
is refused before it can touch the index, the cache or any counter, so a
rejected request leaves no trace.

Assembly walks the tier's posting list, which is already ordered best first
with the probe name as the deterministic tie breaker.  Entries below the score
floor end the walk immediately and the list is trimmed to the limit only after
the floor has been applied, matching the ground-truth answer one for one.

One unit is charged per posting entry examined on a cache miss; a cache hit
replays the stored answer and charges nothing.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_FIELDS = frozenset(("tier", "min_score", "limit"))


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != _FIELDS:
        return False, "bad_keys"
    if spec["tier"] not in index_mod.TIER_BY_NAME:
        return False, "bad_tier"
    floor = spec["min_score"]
    if not isinstance(floor, int) or isinstance(floor, bool):
        return False, "bad_floor_type"
    if not (0 <= floor <= SCORE_MAX):
        return False, "bad_floor"
    limit = spec["limit"]
    if not isinstance(limit, int) or isinstance(limit, bool):
        return False, "bad_limit_type"
    if not (1 <= limit <= LIMIT_MAX):
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["probe"],
        "tier": name,
        "score": score,
        "kbps": record["kbps"],
    }


def run(index, cache, spec, meter=None):
    """Assemble the hits for one validated request."""
    meter = meter if meter is not None else Meter()
    name = spec["tier"]
    limit = spec["limit"]
    floor = spec["min_score"]
    lvl = index_mod.TIER_BY_NAME[name]

    cached = cache.get(spec)
    if cached is not None:
        return list(cached)

    records = index["records"]
    hits = []
    for record_id, score in index["postings"][name]:
        meter.charge(1)
        if score < floor:
            break
        hits.append(_hit(records[record_id], name, score))
        if len(hits) >= limit:
            break

    cache.put(spec, hits)
    return list(hits)
