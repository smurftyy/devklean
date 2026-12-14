"""Read-only report of subtensor Docker images and volumes.

Running a subtensor node or a local network with the repository's Docker
Compose files keeps the chain inside named Docker volumes, and the node
images are large. Docker owns that storage, so Devklean BT only reports it,
with the size Docker gives, through the ``docker`` CLI. It never removes an
image or a volume.

What is matched was read from RaoFoundation/subtensor (``development`` at
17c6919): ``docker-compose.yml`` declares the volumes ``mainnet-lite-volume``,
``mainnet-archive-volume``, ``testnet-lite-volume`` and
``testnet-archive-volume`` and the image ``ghcr.io/raofoundation/subtensor``;
``docker-compose.localnet.yml`` declares ``subtensor-alice`` and
``subtensor-bob``; the local development guide names the
``subtensor-localnet-data`` volume and the
``ghcr.io/raofoundation/subtensor-localnet`` image. Images published under the
older ``ghcr.io/opentensor`` name are matched too.

The command is ``docker system df -v --format "{{json .}}"``; Docker CLI
(``cli/command/formatter/disk_usage.go`` at 40ad3dd) prints one JSON object
whose ``Images`` entries carry ``Repository``, ``Tag`` and ``Size`` and whose
``Volumes`` entries carry ``Name``, ``Labels`` (``k=v`` joined by commas),
``Links`` and ``Size``. ``{{json .}}`` is used instead of ``json`` because it
also works with Docker CLIs older than 23.0.
"""

from __future__ import annotations

import json
import subprocess
from typing import Callable

from devklean import docker_usage
from devklean.ecosystems.base import Action, Finding
from devklean.signatures.registry import RiskLevel

DOCKER_TIMEOUT_SECONDS = 30.0

SUBTENSOR_IMAGES = frozenset(
    {
        "ghcr.io/raofoundation/subtensor",
        "ghcr.io/raofoundation/subtensor-localnet",
        "ghcr.io/opentensor/subtensor",
        "ghcr.io/opentensor/subtensor-localnet",
    }
)

# Volume name (as declared in the compose file) -> whether it holds a synced
# public chain (slow to sync again) rather than a local test network.
SUBTENSOR_VOLUMES = {
    "mainnet-lite-volume": True,
    "mainnet-archive-volume": True,
    "testnet-lite-volume": True,
    "testnet-archive-volume": True,
    "subtensor-alice": False,
    "subtensor-bob": False,
    "subtensor-localnet-data": False,
}

_COMPOSE_VOLUME_LABEL = "com.docker.compose.volume"

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


def _size(value: object) -> int:
    try:
        return docker_usage.parse_human_size(str(value))
    except ValueError:
        return 0  # "N/A" when Docker could not compute it


def _labels(value: object) -> dict[str, str]:
    labels: dict[str, str] = {}
    for part in str(value or "").split(","):
        key, sep, val = part.partition("=")
        if sep:
            labels[key.strip()] = val.strip()
    return labels


def _volume_key(name: str, labels: dict[str, str]) -> str | None:
    declared = labels.get(_COMPOSE_VOLUME_LABEL)
    if declared in SUBTENSOR_VOLUMES:
        return declared
    if name in SUBTENSOR_VOLUMES:
        return name
    # Compose prefixes volume names with the project name: "<project>_<volume>".
    for key in SUBTENSOR_VOLUMES:
        if name.endswith("_" + key):
            return key
    return None


def parse(output: str) -> list[Finding]:
    """Turn ``docker system df -v`` JSON into report-only findings."""
    data = json.loads(output)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    findings: list[Finding] = []

    for image in data.get("Images") or []:
        if not isinstance(image, dict):
            continue
        repo = str(image.get("Repository", ""))
        if repo not in SUBTENSOR_IMAGES:
            continue
        tag = str(image.get("Tag", ""))
        ref = f"{repo}:{tag}" if tag and tag != "<none>" else repo
        findings.append(
            Finding(
                rule_id="bt.docker-image",
                path=f"docker://image/{ref}",
                label=f"subtensor Docker image {ref}",
                kind="docker-image",
                action=Action.REPORT,
                risk=RiskLevel.MEDIUM,
                size=_size(image.get("Size")),
                reason="Node image pulled for Docker Compose or the local network. Docker "
                "owns it, so devklean only reports it. Remove it with "
                f"`docker image rm {ref}` when no container uses it.",
                regenerate=f"`docker pull {ref}`.",
            )
        )

    for volume in data.get("Volumes") or []:
        if not isinstance(volume, dict):
            continue
        name = str(volume.get("Name", ""))
        key = _volume_key(name, _labels(volume.get("Labels")))
        if key is None:
            continue
        synced = SUBTENSOR_VOLUMES[key]
        what = (
            "a synced subtensor chain, which takes a long time to sync again"
            if synced
            else "the chain state of a local subtensor network"
        )
        findings.append(
            Finding(
                rule_id="bt.docker-volume",
                path=f"docker://volume/{name}",
                label=f"subtensor Docker volume {name}",
                kind="docker-volume",
                action=Action.REPORT,
                risk=RiskLevel.HIGH if synced else RiskLevel.MEDIUM,
                size=_size(volume.get("Size")),
                reason=f"Docker volume holding {what}. Docker owns it, so devklean only "
                f"reports it. `docker compose down --volumes` or `docker volume rm {name}` "
                "removes it.",
                regenerate="Synced again from the network."
                if synced
                else "Created again by the next local network run.",
            )
        )
    return findings


def docker_findings(
    *,
    timeout: float = DOCKER_TIMEOUT_SECONDS,
    runner: Runner | None = None,
) -> tuple[list[Finding], str]:
    """Return ``(findings, note)``. Never raises.

    ``note`` is empty on success and otherwise says why Docker was skipped,
    for example when the CLI is missing or the daemon is not running.
    """
    executable = docker_usage._find_docker()
    if executable is None:
        return [], "Docker is not installed"
    try:
        completed = (runner or subprocess.run)(
            [executable, "system", "df", "-v", "--format", "{{json .}}"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return [], f"Docker did not answer within {timeout:g}s"
    except OSError as exc:
        return [], f"could not run docker: {exc}"
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        return [], detail[0] if detail else "the Docker daemon is not available"
    try:
        return parse(completed.stdout), ""
    except (ValueError, TypeError) as exc:
        return [], f"unexpected output from docker system df: {exc}"
