"""Bounded store for assembled list results.

A cached answer is only valid for the exact request that produced it, so the
key covers every request field: tier, score floor and limit.  Two requests that
differ in any field are separate entries and never share an answer.

The resident count is a hard ceiling.  A non-positive capacity means the store
keeps nothing at all; otherwise a put into a full store drops the smallest key
first, which keeps every run reproducible without wall-clock or LRU state.

Values are handed back exactly as they were stored.
"""

from __future__ import annotations


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        self._data = {}
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        return (spec["tier"], spec["min_score"], spec["limit"])

    def get(self, spec):
        key = self.key_of(spec)
        value = self._data.get(key)
        if value is None:
            self.misses += 1
            return None
        self.hits += 1
        return value

    def put(self, spec, value):
        if self.capacity <= 0:
            return
        key = self.key_of(spec)
        if key not in self._data and len(self._data) >= self.capacity:
            victims = sorted(self._data)
            self._data.pop(victims[0])
        self._data[key] = value

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return sorted(self._data)
