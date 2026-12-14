from __future__ import annotations

from devklean.cli.commands.common import scan_directory
from devklean.config.models import AppConfig
from devklean.docker_usage import DockerReport, query_docker_usage
from devklean.output.base import Renderer


def run_scan(args, renderer: Renderer, config: AppConfig) -> int:
    """Scan for cleanable directories and display results without deleting."""
    enabled = getattr(config.defaults, "docker", True)
    queried: list[DockerReport] = []

    def docker_report() -> DockerReport:
        # Queried lazily, once, after scan_directory has validated the path.
        if not queried:
            queried.append(query_docker_usage(enabled=enabled))
        return queried[0]

    exit_code, found = scan_directory(args, renderer, config, docker=docker_report)
    if exit_code != 0 or found is None:
        return exit_code

    renderer.scan_summary(found, docker=docker_report())
    renderer.dry_run_nothing_deleted()
    return 0
