"""In-process registry of scan results for the MCP server.

``scan`` stores what it found under an opaque ``scan_id`` and gives each item an
opaque ``item_id``. ``clean`` accepts only those ids, never raw paths, so an
agent can only act on something the server itself discovered, recently, inside
the allowed roots.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

from devklean.models import CleanableItem

DEFAULT_SCAN_TTL_SECONDS = 15 * 60
DEFAULT_MAX_SCANS = 32


class ScanNotFoundError(LookupError):
    """The ``scan_id`` is unknown or has expired."""


@dataclass(frozen=True)
class ScanRecord:
    scan_id: str
    root: str
    created_at: float
    expires_at: float
    items: dict[str, CleanableItem]


class ScanRegistry:
    """Thread-safe store of recent scans, bounded by age and count."""

    def __init__(
        self,
        ttl_seconds: float = DEFAULT_SCAN_TTL_SECONDS,
        max_scans: int = DEFAULT_MAX_SCANS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._ttl = ttl_seconds
        self._max = max_scans
        self._clock = clock
        self._lock = threading.Lock()
        self._scans: OrderedDict[str, ScanRecord] = OrderedDict()

    def add(self, root: str, items: list[CleanableItem]) -> ScanRecord:
        now = self._clock()
        ids = _unique_ids(len(items))
        record = ScanRecord(
            scan_id="scan_" + secrets.token_hex(8),
            root=root,
            created_at=now,
            expires_at=now + self._ttl,
            items=dict(zip(ids, items)),
        )
        with self._lock:
            self._purge(now)
            self._scans[record.scan_id] = record
            while len(self._scans) > self._max:
                self._scans.popitem(last=False)
        return record

    def get(self, scan_id: str) -> ScanRecord:
        now = self._clock()
        with self._lock:
            self._purge(now)
            record = self._scans.get(scan_id)
        if record is None:
            raise ScanNotFoundError(
                f"Unknown or expired scan_id '{scan_id}'. Run scan again to get fresh ids."
            )
        return record

    def _purge(self, now: float) -> None:
        expired = [key for key, rec in self._scans.items() if rec.expires_at <= now]
        for key in expired:
            del self._scans[key]


def _unique_ids(count: int) -> list[str]:
    ids: set[str] = set()
    ordered: list[str] = []
    while len(ordered) < count:
        candidate = "item_" + secrets.token_hex(4)
        if candidate not in ids:
            ids.add(candidate)
            ordered.append(candidate)
    return ordered
