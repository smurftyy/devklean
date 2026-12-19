"""Installed versions of the tools Devklean BT's rules were written against.

The locations in :mod:`.locations` were read from specific releases. When a
newer release moves a cache or renames a file, the rules can fall behind, so
``devklean-bt doctor`` shows which versions are installed next to the
versions the rules were checked against.

Nothing is executed. Python packages are looked up with
:mod:`importlib.metadata`, first in devklean's own environment and then in the
environment of the ``btcli`` found on ``PATH`` (its ``*.dist-info``
directories, located from the interpreter named on its first line). pm2's
version is read from the ``package.json`` next to the ``pm2`` script found on
``PATH``: running ``pm2 -v`` would start the pm2 daemon (pm2 7.1.4
``lib/binaries/CLI.js`` connects to it before the version option is parsed).
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
from importlib import metadata
from typing import Callable, Mapping

# The release each tool's locations were read from (docs/devklean-bt.md, "Sources").
VALIDATED: Mapping[str, str] = {
    "bittensor": "11.3.11",
    "bittensor-cli": "9.23.2",
    "async-substrate-interface": "2.2.1",
    "pm2": "7.1.4",
}

_PYTHON_PACKAGES = ("bittensor", "bittensor-cli", "async-substrate-interface")
_VERSION_LINE = re.compile(r"^Version:\s*(\S+)\s*$", re.MULTILINE)
_MAX_SHEBANG = 512


def _dist_name(package: str) -> str:
    return package.replace("-", "_")


def _local_version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def _btcli_prefix(which: Callable[[str], str | None]) -> str | None:
    """The environment prefix of the ``btcli`` on PATH, from its shebang line."""
    script = which("btcli")
    if not script:
        return None
    try:
        with open(script, "rb") as handle:
            first = handle.readline(_MAX_SHEBANG)
    except OSError:
        return None
    if not first.startswith(b"#!"):
        return None
    interpreter = first[2:].decode("utf-8", "replace").strip().split(" ")[0]
    if not os.path.isabs(interpreter):
        return None
    return os.path.dirname(os.path.dirname(interpreter))


def _prefix_version(prefix: str, package: str) -> str | None:
    name = _dist_name(package)
    patterns = (
        os.path.join(prefix, "lib", "python3*", "site-packages", f"{name}-*.dist-info"),
        os.path.join(prefix, "Lib", "site-packages", f"{name}-*.dist-info"),
    )
    for pattern in patterns:
        for dist in sorted(glob.glob(pattern)):
            try:
                with open(os.path.join(dist, "METADATA"), encoding="utf-8") as handle:
                    match = _VERSION_LINE.search(handle.read(4096))
            except OSError:
                continue
            if match:
                return match.group(1)
    return None


def _pm2_version(which: Callable[[str], str | None]) -> str | None:
    script = which("pm2")
    if not script:
        return None
    package = os.path.join(
        os.path.dirname(os.path.dirname(os.path.realpath(script))), "package.json"
    )
    try:
        with open(package, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if (
        isinstance(data, dict)
        and data.get("name") == "pm2"
        and isinstance(data.get("version"), str)
    ):
        return str(data["version"])
    return None


def installed(which: Callable[[str], str | None] = shutil.which) -> dict[str, str | None]:
    """Installed version of each tool in :data:`VALIDATED`, or None if not found."""
    prefix = _btcli_prefix(which)
    found: dict[str, str | None] = {}
    for package in _PYTHON_PACKAGES:
        version = _local_version(package)
        if version is None and prefix:
            version = _prefix_version(prefix, package)
        found[package] = version
    found["pm2"] = _pm2_version(which)
    return found


def _major_minor(version: str) -> tuple[str, ...]:
    return tuple(version.split(".")[:2])


def differs(package: str, version: str | None) -> bool:
    """True when ``version`` has another major or minor number than the validated one."""
    return version is not None and _major_minor(version) != _major_minor(VALIDATED[package])
