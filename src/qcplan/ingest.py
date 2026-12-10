"""Intake for raw manifest lines.

Every manifest line is validated against the documented probe contract; a line
that fails any rule is rejected with a short reason code and never reaches the
index.  The rules mirror the independent ground-truth reader used by the
measurement script, so the accepted set is exactly the probe table every later
stage is scored against.

Accepted lines are normalised exactly once: the defect spelling is folded to
lower case and the four numeric segments become integers.  Ids are assigned in
acceptance order starting at 0.

Each raw line is charged one unit for the split; accepted lines carry no extra
intake charge because filing them is charged by the index stage.
"""

from __future__ import annotations

import re

from . import Meter

KINDS = ("clean", "banding", "blocky", "blur")
_KIND_SET = frozenset(KINDS)

_NAME = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,8}\Z")

W_MIN, W_MAX = 128, 7680
H_MIN, H_MAX = 128, 4320
RATE_MIN, RATE_MAX = 400, 100000
MS_MIN, MS_MAX = 1000, 7200000


def clean_kind(kind):
    """Normalise a defect spelling for display."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def parse_lines(lines, meter=None):
    """Split raw lines into validated records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the number
    of lines dropped for it; ids are assigned in acceptance order starting at 0.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}

    for line in lines:
        meter.charge(1)
        parts = line.strip().split("|")
        if len(parts) != 6:
            _bump(reasons, "bad_fields")
            continue

        name, kind, d1_text, d2_text, rate_text, ms_text = parts
        if not _NAME.match(name):
            _bump(reasons, "bad_name")
            continue

        kind = kind.strip().lower()
        if kind not in _KIND_SET:
            _bump(reasons, "bad_kind")
            continue

        if not _DIGITS.match(d1_text) or not _DIGITS.match(d2_text):
            _bump(reasons, "bad_dim_text")
            continue
        if not _DIGITS.match(rate_text) or not _DIGITS.match(ms_text):
            _bump(reasons, "bad_number_text")
            continue

        d1, d2 = int(d1_text), int(d2_text)
        rate, ms = int(rate_text), int(ms_text)

        if d1 % 2 or d2 % 2:
            _bump(reasons, "bad_dim_parity")
            continue
        if not (W_MIN <= d1 <= W_MAX and H_MIN <= d2 <= H_MAX):
            _bump(reasons, "bad_dim_range")
            continue
        if not (RATE_MIN <= rate <= RATE_MAX):
            _bump(reasons, "bad_rate")
            continue
        if not (MS_MIN <= ms <= MS_MAX):
            _bump(reasons, "bad_duration")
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

    return records, reasons
