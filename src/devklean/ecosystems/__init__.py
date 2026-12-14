"""Ecosystem packs: home-directory and toolchain clutter outside a project tree.

The core scanner (``devklean.scanner``) finds artifact directories *inside* a
project tree by name. Some ecosystems also leave clutter in fixed per-user
locations (``~/.bittensor``, ``~/.cache/...``) or next to a specific checkout,
and mix it with files that must never be touched (wallet keys, address books,
configuration).

An ecosystem pack answers one question with fixed, maintainer-written rules:
"what does this ecosystem leave on disk, and what may devklean do with each
item?" Every finding carries an :class:`Action` decided by the rule table, not
by a heuristic score:

- ``CLEAN``     regenerable cache, selected by default for ``clean``
- ``OPT_IN``    regenerable but costly to rebuild, or shared with other
                tools; cleaned only when the user passes the matching flag
- ``REPORT``    shown with its size, never cleaned (may hold state that
                cannot be regenerated)
- ``PROTECTED`` user data or key material; listed so the user can see that
                devklean found it and left it alone, never cleaned

Packs reuse devklean's trash pipeline (``devklean.deletion.delete_items``), so
cleaned items land in the OS trash and appear in ``devklean history``.

The first pack is :mod:`devklean.ecosystems.bittensor`.
"""

from __future__ import annotations

from devklean.ecosystems.base import Action, Finding, path_size

__all__ = ["Action", "Finding", "path_size"]
