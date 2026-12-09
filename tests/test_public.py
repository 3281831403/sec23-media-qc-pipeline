"""Public checks for sec23-media-qc-pipeline.

The batch below is generated deterministically so a failure is reproducible.
Nothing here measures a budget; it pins the contract the counted targets are
built on: what a batch reports about itself, what a hit looks like, how the
score floor narrows a result, that the payload round-trips and that the summary
carries the documented fields.
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from qcplan import cache, index, pipeline, query  # noqa: E402

DIMS = ((720, 480), (1280, 720), (1920, 1080), (2560, 1440), (3840, 2160))
RATES = (800, 1200, 2000, 4000, 6000, 12000, 20000)
KINDS = ("clean", "banding", "blocky", "blur")
DURATIONS = (2000, 8000, 30000, 120000, 600000, 3600000)
LEVELS = index.TIERS
TIER_BY_NAME = index.TIER_BY_NAME

_NAME = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,8}\Z")


def make_lines(seed, n):
    """Deterministic batch of well formed lines."""
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        d1, d2 = rng.choice(DIMS)
        kind = rng.choice(KINDS)
        if rng.random() < 0.15:
            kind = kind.upper()
        lines.append(
            "p%04d|%s|%d|%d|%d|%d"
            % (position + 1, kind, d1, d2, rng.choice(RATES), rng.choice(DURATIONS))
        )
    return lines


def bad_lines():
    """Twenty malformed lines covering the rejection reasons."""
    return [
        "not-a-probe-line",
        "p0001|clean|1920|1080|6000",
        "p0001|clean|1920|1080|6000|60000|extra",
        "",
        "P0001|clean|1920|1080|6000|60000",
        "0001|clean|1920|1080|6000|60000",
        "p|clean|1920|1080|6000|60000",
        "p0001|noise|1920|1080|6000|60000",
        "p0001||1920|1080|6000|60000",
        "p0001|cleanx|1920|1080|6000|60000",
        "p0001|clean|1921|1080|6000|60000",
        "p0001|clean|1920|1081|6000|60000",
        "p0001|clean|0|1080|6000|60000",
        "p0001|clean|1920|99999|6000|60000",
        "p0001|clean|abcdef|1080|6000|60000",
        "p0001|clean|1920|1080|100|60000",
        "p0001|clean|1920|1080|200000|60000",
        "p0001|clean|1920|1080|6000|500",
        "p0001|clean|1920|1080|6000|9000000",
        "p0001|clean|1920|1080|6000|1s",
    ]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        name, kind, d1_text, d2_text, rate_text, ms_text = parts
        if not _NAME.match(name):
            continue
        kind = kind.lower()
        if kind not in KINDS:
            continue
        if not _DIGITS.match(d1_text) or not _DIGITS.match(d2_text):
            continue
        if not _DIGITS.match(rate_text) or not _DIGITS.match(ms_text):
            continue
        d1, d2 = int(d1_text), int(d2_text)
        rate, ms = int(rate_text), int(ms_text)
        if d1 % 2 or d2 % 2:
            continue
        if not (128 <= d1 <= 7680 and 128 <= d2 <= 4320):
            continue
        if not (400 <= rate <= 100000):
            continue
        if not (1000 <= ms <= 7200000):
            continue
        records.append(
            {
                "id": len(records),
                "probe": name,
                "defect": kind,
                "w": d1,
                "h": d2,
                "kbps": rate,
                "ms": ms,
            }
        )
    return records


def reference_score(record, lvl):
    """Ground truth score for one record at one target."""
    value = 600 + (400 * min(record["kbps"], lvl["kbps"])) // lvl["kbps"] - (record["ms"] // 40000)
    if value < 0:
        return 0
    if value > 1000:
        return 1000
    return value


def reference_hits(records, spec):
    """Ground truth answer for one request."""
    lvl = TIER_BY_NAME[spec["tier"]]
    rows = []
    for record in records:
        if record["w"] < lvl["w"] or record["h"] < lvl["h"]:
            continue
        score = reference_score(record, lvl)
        if score < spec["min_score"]:
            continue
        rows.append((score, record))
    rows.sort(key=lambda pair: (-pair[0], pair[1]["probe"]))
    return [
        {
            "id": record["probe"],
            "tier": lvl["name"],
            "score": score,
            "kbps": record["kbps"],
        }
        for score, record in rows[: spec["limit"]]
    ]


def test_batch_counts_clean_and_malformed():
    lines = make_lines(11, 40) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["probes"] == 40
    assert report["rejected"] == len(bad_lines())
    assert report["total"] == len(lines)
    assert sum(report["reject_reasons"].values()) == len(bad_lines())


def test_request_shape_and_order():
    lines = make_lines(12, 60)
    state = pipeline.build(lines)
    spec = {"tier": LEVELS[0]["name"], "min_score": 0, "limit": 5}
    answer = pipeline.plan(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    assert isinstance(hits, list) and len(hits) == 5
    for hit in hits:
        assert set(hit) == {"id", "tier", "score", "kbps"}
        assert isinstance(hit["id"], str)
        assert hit["tier"] == LEVELS[0]["name"]
        assert isinstance(hit["score"], int) and not isinstance(hit["score"], bool)
        assert isinstance(hit["kbps"], int) and not isinstance(hit["kbps"], bool)
    order = [(-hit["score"], hit["id"]) for hit in hits]
    assert order == sorted(order)


def test_score_floor_narrows_result():
    lines = make_lines(13, 80)
    records = parse_reference(lines)
    state = pipeline.build(lines)
    for spec in (
        {"tier": LEVELS[0]["name"], "min_score": 450, "limit": 4},
        {"tier": LEVELS[-1]["name"], "min_score": 600, "limit": 3},
        {"tier": LEVELS[1]["name"], "min_score": 750, "limit": 6},
    ):
        got = [hit["id"] for hit in pipeline.plan(state, spec)["hits"]]
        want = [hit["id"] for hit in reference_hits(records, spec)]
        assert got == want, spec


def test_serialized_payload_roundtrips():
    lines = make_lines(14, 60) + bad_lines()
    records = parse_reference(lines)
    state = pipeline.build(lines)
    data = index.serialize(state["index"])
    assert isinstance(data, bytes) and data
    restored = index.deserialize(data)
    assert index.serialize(restored) == data
    for spec in (
        {"tier": LEVELS[0]["name"], "min_score": 450, "limit": 4},
        {"tier": LEVELS[-1]["name"], "min_score": 600, "limit": 2},
        {"tier": LEVELS[1]["name"], "min_score": 600, "limit": 6},
    ):
        from_copy = query.run(restored, cache.Cache(8), spec)
        assert [hit["id"] for hit in from_copy] == [
            hit["id"] for hit in reference_hits(records, spec)
        ], spec


def test_summary_schema_and_rendered_text():
    lines = make_lines(15, 50)
    state = pipeline.build(lines)
    assert pipeline.plan(state, {"tier": LEVELS[0]["name"], "min_score": 0, "limit": 3})["ok"] is True
    report = pipeline.summarize(state)
    expected = {
        "probes",
        "rejected",
        "reject_reasons",
        "total",
        "placements",
        "plans",
        "candidates",
        "cache_hits",
        "cache_misses",
        "top_defects",
        "schema",
    }
    assert set(report) == expected
    assert report["schema"] == "1"
    assert report["plans"] == 1
    assert report["probes"] == 50
    rendered = pipeline.text(state)
    parsed = json.loads(rendered)
    assert parsed == report
    assert parsed["top_defects"]
    for entry in parsed["top_defects"]:
        assert isinstance(entry, list) and len(entry) == 2
        assert isinstance(entry[0], str) and isinstance(entry[1], int)
