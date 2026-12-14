"""Read-only Docker disk-usage reporting via the Docker CLI.

Docker keeps images, containers, volumes and build cache in its own storage
(inside a virtual disk on Docker Desktop for macOS and Windows), not in
project directories. devklean never reads or touches that storage directly;
it asks the ``docker`` CLI what Docker itself reports, and the result is
shown for information only. Nothing here is ever cleaned, trashed or
recorded in history.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable

STATUS_OK = "ok"
STATUS_DISABLED = "disabled"
STATUS_NOT_INSTALLED = "not_installed"
STATUS_DAEMON_UNAVAILABLE = "daemon_unavailable"
STATUS_TIMEOUT = "timeout"
STATUS_ERROR = "error"

DEFAULT_TIMEOUT_SECONDS = 10.0

# `docker system df --format json` prints one JSON object per line with string
# fields Type, TotalCount, Active, Size and Reclaimable. Sizes are rendered by
# go-units HumanSize (decimal units: B, kB, MB, GB, ...), and Reclaimable may
# carry a percentage suffix such as "1.2GB (40%)".
DOCKER_DF_COMMAND = ("docker", "system", "df", "--format", "json")

_DECIMAL_UNITS = {
    "B": 1,
    "kB": 1000,
    "KB": 1000,
    "MB": 1000**2,
    "GB": 1000**3,
    "TB": 1000**4,
    "PB": 1000**5,
    "EB": 1000**6,
    "ZB": 1000**7,
    "YB": 1000**8,
}
_SIZE_PATTERN = re.compile(r"^\s*([0-9]*\.?[0-9]+(?:[eE][+-]?[0-9]+)?)\s*([kKMGTPEZY]?B)\b")


@dataclass(frozen=True)
class DockerUsageRow:
    """One line of ``docker system df``: images, containers, volumes or build cache."""

    type: str
    total_count: int
    active_count: int
    size: int
    reclaimable: int


@dataclass(frozen=True)
class DockerReport:
    status: str
    rows: tuple[DockerUsageRow, ...] = field(default=())
    message: str = ""

    @property
    def available(self) -> bool:
        return self.status == STATUS_OK

    @property
    def total_size(self) -> int:
        return sum(row.size for row in self.rows)

    @property
    def total_reclaimable(self) -> int:
        return sum(row.reclaimable for row in self.rows)


def parse_human_size(value: str) -> int:
    """Convert a Docker size string (``"1.234GB"``, ``"0B"``) to bytes."""
    match = _SIZE_PATTERN.match(value)
    if not match:
        raise ValueError(f"unrecognized Docker size {value!r}")
    number, unit = match.groups()
    multiplier = _DECIMAL_UNITS.get(unit)
    if multiplier is None:
        raise ValueError(f"unrecognized Docker size unit in {value!r}")
    return int(round(float(number) * multiplier))


def parse_system_df(output: str) -> tuple[DockerUsageRow, ...]:
    """Parse the JSON-lines output of ``docker system df --format json``."""
    rows: list[DockerUsageRow] = []
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        data = json.loads(line)
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object per line")
        try:
            rows.append(
                DockerUsageRow(
                    type=str(data["Type"]),
                    total_count=int(str(data["TotalCount"])),
                    active_count=int(str(data["Active"])),
                    size=parse_human_size(str(data["Size"])),
                    reclaimable=parse_human_size(str(data["Reclaimable"])),
                )
            )
        except KeyError as exc:
            raise ValueError(f"missing field {exc} in docker system df output") from exc
    if not rows:
        raise ValueError("docker system df returned no rows")
    return tuple(rows)


Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def _find_docker() -> str | None:
    return shutil.which("docker")


def query_docker_usage(
    *,
    enabled: bool = True,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    runner: Runner | None = None,
    find_docker: Callable[[], str | None] | None = None,
) -> DockerReport:
    """Ask the Docker CLI for disk usage. Never raises; failures become a status."""
    if not enabled:
        return DockerReport(status=STATUS_DISABLED, message="disabled in config")

    executable = (find_docker or _find_docker)()
    if executable is None:
        return DockerReport(status=STATUS_NOT_INSTALLED, message="docker CLI not found")

    command = [executable, *DOCKER_DF_COMMAND[1:]]
    try:
        completed = (runner or subprocess.run)(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return DockerReport(
            status=STATUS_TIMEOUT,
            message=f"docker system df did not answer within {timeout:g}s",
        )
    except OSError as exc:
        return DockerReport(status=STATUS_ERROR, message=f"could not run docker: {exc}")

    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        return DockerReport(
            status=STATUS_DAEMON_UNAVAILABLE,
            message=detail[0] if detail else f"docker exited with {completed.returncode}",
        )

    try:
        rows = parse_system_df(completed.stdout)
    except ValueError as exc:
        return DockerReport(status=STATUS_ERROR, message=f"unexpected output: {exc}")

    return DockerReport(status=STATUS_OK, rows=rows)
