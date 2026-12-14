"""Read-only check for running subtensor nodes.

Local chain state must not be removed while a node has its database open;
``scripts/localnet.sh`` itself stops recorded nodes before it purges. Devklean
BT never stops a process, so it only asks whether any ``node-subtensor``
process is running and refuses to offer localnet state if one is, or if the
answer is unknown.
"""

from __future__ import annotations

import os
import subprocess
import sys

from devklean.ecosystems.bittensor.locations import SUBTENSOR_EXECUTABLE

_PS_TIMEOUT_SECONDS = 5


def _from_proc(proc: str) -> set[int] | None:
    found: set[int] = set()
    try:
        entries = os.listdir(proc)
    except OSError:
        return None
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(os.path.join(proc, entry, "comm"), encoding="utf-8") as handle:
                name = handle.read().strip()
        except OSError:
            # The process exited between listdir and open, or is not ours to read.
            continue
        if name == SUBTENSOR_EXECUTABLE:
            found.add(int(entry))
    return found


def _from_ps() -> set[int] | None:
    try:
        result = subprocess.run(
            ["ps", "-A", "-o", "pid=", "-o", "comm="],
            capture_output=True,
            text=True,
            timeout=_PS_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    found: set[int] = set()
    for line in result.stdout.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or not parts[0].isdigit():
            continue
        # macOS prints the full executable path in ``comm``.
        if os.path.basename(parts[1].strip()) == SUBTENSOR_EXECUTABLE:
            found.add(int(parts[0]))
    return found


def running_node_pids(proc: str = "/proc") -> set[int] | None:
    """Return the PIDs of running ``node-subtensor`` processes.

    Returns ``None`` when the process list cannot be read, which callers must
    treat as "a node may be running". Nodes inside Docker containers are
    visible here on Linux and are counted too, which only makes the answer
    more cautious.
    """
    if sys.platform.startswith("win"):
        return None
    if os.path.isdir(proc):
        pids = _from_proc(proc)
        if pids is not None:
            return pids
    return _from_ps()
