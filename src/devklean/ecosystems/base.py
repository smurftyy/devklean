"""Shared types for ecosystem packs."""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum

from devklean.models import CleanableItem
from devklean.signatures.registry import RiskLevel


class Action(Enum):
    """What devklean may do with a finding. Fixed per rule, never computed."""

    CLEAN = "clean"
    OPT_IN = "opt_in"
    REPORT = "report"
    PROTECTED = "protected"


@dataclass(frozen=True)
class Finding:
    """One item an ecosystem pack found on disk.

    ``rule_id`` names the rule in the pack's table that produced the finding,
    so every verdict can be traced to a single, documented entry. ``opt_in``
    names the flag group (for example ``"model-caches"``) that must be enabled
    before an ``OPT_IN`` finding is cleaned; it is empty for other actions.
    """

    rule_id: str
    path: str
    label: str
    kind: str
    action: Action
    risk: RiskLevel
    size: int
    reason: str
    regenerate: str
    opt_in: str = ""
    is_file: bool = False
    modified: float | None = None

    def to_cleanable(self) -> CleanableItem:
        return CleanableItem(
            path=self.path,
            name=os.path.basename(self.path),
            size=self.size,
            display_label=self.label,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "path": self.path,
            "label": self.label,
            "kind": self.kind,
            "action": self.action.value,
            "risk": self.risk.value,
            "size": self.size,
            "reason": self.reason,
            "regenerate": self.regenerate,
            "opt_in": self.opt_in or None,
            "is_file": self.is_file,
            "modified": self.modified,
        }


def path_size(path: str) -> tuple[int, float | None]:
    """Return ``(bytes, newest_mtime)`` for a file or directory.

    Symlinks are never followed and never counted, matching
    ``devklean.scanner.scanner.get_dir_size``. Unreadable entries are skipped.
    """
    try:
        st = os.lstat(path)
    except OSError:
        return 0, None
    if os.path.islink(path):
        return 0, st.st_mtime
    if not os.path.isdir(path):
        return st.st_size, st.st_mtime

    total = 0
    newest = st.st_mtime
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            est = entry.stat(follow_symlinks=False)
                            total += est.st_size
                            if est.st_mtime > newest:
                                newest = est.st_mtime
                    except OSError:
                        pass
        except OSError:
            pass
    return total, newest
