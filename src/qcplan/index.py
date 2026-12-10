"""Tier scoring, filing and serialisation.

Each accepted probe is filed only under the tiers whose minimum frame size it
reaches; the posting lists are ordered best-first, so a request walks one short
list and stops as soon as the entries fall below its score floor instead of
scanning the whole probe table.

The score is the documented estimate of how well a probe survives a tier::

    score = clamp(600 + 400 * min(kbps, tier_kbps) // tier_kbps
                       - ms // 40000, 0, 1000)

It is always an integer; the bitrate term saturates at the tier's own bitrate
and long durations pay a penalty.

Serialisation is a compact, fully deterministic binary layout (no wall clock,
no whitespace).  Postings are rebuilt from the frame sizes on reload, so the
payload only carries the probe records plus a short header.
"""

from __future__ import annotations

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

_MAGIC = b"QCP1"
_VERSION = 1


def score_of(record, lvl):
    """Integer score for one probe at one tier."""
    value = 600 + (400 * min(record["kbps"], lvl["kbps"])) // lvl["kbps"]
    value -= record["ms"] // 40000
    if value < 0:
        return 0
    if value > SCORE_MAX:
        return SCORE_MAX
    return value


def feeds(record, lvl):
    """True when the probe's frame size reaches the tier minimum."""
    return record["w"] >= lvl["w"] and record["h"] >= lvl["h"]


def _structure(records, postings):
    return {
        "records": list(records),
        "tiers": [dict(lvl) for lvl in TIERS],
        "postings": postings,
        "placements": sum(len(ids) for ids in postings.values()),
    }


def _build_postings(records, meter=None):
    """File each record under every tier it reaches, best first per tier."""
    meter = meter if meter is not None else Meter()
    postings = {tier["name"]: [] for tier in TIERS}
    for record in records:
        meter.charge(1)
        for lvl in TIERS:
            if feeds(record, lvl):
                postings[lvl["name"]].append(
                    (record["id"], score_of(record, lvl))
                )
    for lvl in TIERS:
        entries = postings[lvl["name"]]
        entries.sort(
            key=lambda entry: (
                -entry[1],
                records[entry[0]]["probe"],
            )
        )
    return postings


def build(records, meter=None):
    """File every probe under the tiers it reaches; one unit per probe."""
    meter = meter if meter is not None else Meter()
    postings = _build_postings(records, meter=meter)
    return _structure(records, postings)


# --------------------------------------------------------------------------- #
# compact deterministic binary layout
# --------------------------------------------------------------------------- #
def _u32(value):
    return value.to_bytes(4, "big")


def _take_u32(data, offset):
    return int.from_bytes(data[offset:offset + 4], "big"), offset + 4


def _pack_uint(value):
    """Big-endian minimal-width unsigned integer, one length byte first."""
    if value < 0:
        raise ValueError("unsigned value expected")
    if value == 0:
        body = b"\x00"
    else:
        body = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return bytes([len(body)]) + body


def _unpack_uint(data, offset):
    width = data[offset]
    offset += 1
    value = int.from_bytes(data[offset:offset + width], "big")
    return value, offset + width


def serialize(index):
    """Write the index out as deterministic bytes."""
    records = index["records"]
    kind_codes = {name: position for position, name in enumerate(
        ("clean", "banding", "blocky", "blur")
    )}
    out = [_MAGIC, bytes([_VERSION]), _u32(len(records))]
    for record in records:
        probe = record["probe"].encode("utf-8")
        out.append(_pack_uint(len(probe)))
        out.append(probe)
        # layout (28 bits, one u32): kind (2 bits) | w (13 bits) | h (13 bits)
        packed = (
            (kind_codes[record["defect"]] << 26)
            | (record["w"] << 13)
            | record["h"]
        )
        out.append(_u32(packed))
        out.append(_pack_uint(record["kbps"]))
        out.append(_pack_uint(record["ms"]))
    return b"".join(out)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if data[:4] != _MAGIC:
        raise ValueError("unknown index payload")
    if data[4] != _VERSION:
        raise ValueError("unsupported index version")
    offset = 5
    count, offset = _take_u32(data, offset)
    kind_names = ("clean", "banding", "blocky", "blur")
    records = []
    for _ in range(count):
        name_len, offset = _unpack_uint(data, offset)
        probe = data[offset:offset + name_len].decode("utf-8")
        offset += name_len
        packed, offset = _take_u32(data, offset)
        defect = kind_names[packed >> 26]
        w = (packed >> 13) & 0x1FFF
        h = packed & 0x1FFF
        kbps, offset = _unpack_uint(data, offset)
        ms, offset = _unpack_uint(data, offset)
        records.append(
            {
                "id": len(records),
                "probe": probe,
                "defect": defect,
                "w": w,
                "h": h,
                "kbps": kbps,
                "ms": ms,
            }
        )
    if offset != len(data):
        raise ValueError("trailing bytes in index payload")
    postings = _build_postings(records)
    return _structure(records, postings)
