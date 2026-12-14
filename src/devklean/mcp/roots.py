"""Directory scoping for the MCP server.

Every path a tool receives is resolved to its real path and must fall inside
one of the allowed roots configured when the server starts. Symbolic links are
resolved before the check, so a link inside a root that points outside it is
rejected.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Sequence

from devklean.deletion.safety import SafetyValidator


class ScopeError(ValueError):
    """A path is outside the allowed roots or otherwise not usable."""


def _norm(path: str) -> str:
    normalized = os.path.normpath(path)
    if os.name == "nt":
        return normalized.lower()
    return normalized


def _is_within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([_norm(path), _norm(root)]) == _norm(root)
    except ValueError:
        # Different drives on Windows.
        return False


class AllowedRoots:
    """The directories the MCP server may read and clean.

    Roots are resolved to real paths once, at startup. A root may not be the
    filesystem root or a protected system directory, since that would make the
    scope meaningless.
    """

    def __init__(self, roots: Iterable[str], validator: SafetyValidator | None = None) -> None:
        self._validator = validator or SafetyValidator()
        resolved: list[str] = []
        for raw in roots:
            real = os.path.realpath(os.path.expanduser(raw))
            if not os.path.isdir(real):
                raise ScopeError(f"Allowed root '{raw}' is not a directory.")
            if _norm(real) == _norm(os.path.abspath(os.sep)) or os.path.dirname(real) == real:
                raise ScopeError(f"Allowed root '{raw}' is a filesystem root.")
            violation = self._validator.validate(real)
            if violation is not None and violation.rule == "protected_system_directory":
                raise ScopeError(f"Allowed root '{raw}' is a protected system directory.")
            if real not in resolved:
                resolved.append(real)
        if not resolved:
            raise ScopeError("At least one allowed root is required.")
        self._roots: tuple[str, ...] = tuple(resolved)

    @classmethod
    def default(cls) -> AllowedRoots:
        """The user's home directory, used when no ``--root`` is given."""
        return cls([str(Path.home())])

    @property
    def roots(self) -> Sequence[str]:
        return self._roots

    def contains(self, real_path: str) -> bool:
        return any(_is_within(real_path, root) for root in self._roots)

    def resolve_dir(self, path: str) -> str:
        """Resolve ``path`` to a real directory inside the allowed roots.

        Relative paths are resolved against the first allowed root, not the
        server's working directory, which MCP clients do not control.
        """
        if not isinstance(path, str) or not path.strip():
            raise ScopeError("A path is required.")
        if "\x00" in path:
            raise ScopeError("Path contains a null byte.")
        expanded = os.path.expanduser(path)
        if not os.path.isabs(expanded):
            expanded = os.path.join(self._roots[0], expanded)
        real = os.path.realpath(expanded)
        if not self.contains(real):
            raise ScopeError(f"'{path}' is outside the allowed roots ({', '.join(self._roots)}).")
        if not os.path.isdir(real):
            raise ScopeError(f"'{path}' is not a directory.")
        return real
