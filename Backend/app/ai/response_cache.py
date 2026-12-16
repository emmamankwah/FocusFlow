"""Short-lived in-process cache for AI responses.

Expensive model calls are skipped when the same user asks the same question
against the same data. Cache keys include the user id and a fingerprint of the
authoritative context, so answers cannot leak between users or survive data
changes. Entries are bounded and expire after a short TTL.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from typing import Any


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


DEFAULT_TTL = max(1, _int("AI_CACHE_TTL_SECONDS", 90))
MAX_ENTRIES = max(1, _int("AI_CACHE_MAX_ENTRIES", 512))


def normalize(text: str) -> str:
    """Collapse case and whitespace so equivalent phrasings share a key."""
    return " ".join(str(text).lower().split())


def make_key(*parts: Any) -> str:
    """Hash the ordered key parts into a stable, fixed-size key."""
    payload = json.dumps(parts, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ResponseCache:
    def __init__(self, max_entries: int = MAX_ENTRIES) -> None:
        self._entries: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self._max_entries = max(1, max_entries)
        self.hits = 0
        self.misses = 0

    @staticmethod
    def make_key(*parts: Any) -> str:
        return make_key(*parts)

    @staticmethod
    def normalize(text: str) -> str:
        return normalize(text)

    def get(self, key: str) -> Any | None:
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                self.misses += 1
                return None

            expires_at, value = item
            if expires_at <= time.monotonic():
                del self._entries[key]
                self.misses += 1
                return None

            self._entries.move_to_end(key)
            self.hits += 1
            if isinstance(value, (dict, list)):
                return copy.deepcopy(value)
            return value

    def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        stored = copy.deepcopy(value) if isinstance(value, (dict, list)) else value
        with self._lock:
            lifetime = max(1, DEFAULT_TTL if ttl is None else ttl)
            self._entries[key] = (time.monotonic() + lifetime, stored)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self.hits = 0
            self.misses = 0

    def stats(self) -> dict:
        with self._lock:
            return {
                "hits": self.hits,
                "misses": self.misses,
                "entries": len(self._entries),
            }


response_cache = ResponseCache()
