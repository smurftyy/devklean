from __future__ import annotations

import os
from typing import Callable

from devklean.config.models import AppConfig
from devklean.docker_usage import DockerReport
from devklean.logging_setup import get_logger
from devklean.models import CleanableItem
from devklean.output.base import Renderer
from devklean.scanner.scanner import scan_tree


def resolve_root(path: str, renderer: Renderer) -> str | None:
    """Resolve ``path`` to an absolute directory, reporting and returning
    ``None`` if it isn't one.

    Shared by every command that takes a directory argument (``scan``,
    ``clean``, ``analyze``, ``explain``) so they agree on what "invalid
    directory" means.
    """
    root = os.path.abspath(path)
    if not os.path.isdir(root):
        renderer.invalid_directory(root)
        return None
    return root


def scan_directory(
    args,
    renderer: Renderer,
    config: AppConfig,
    docker: Callable[[], DockerReport] | None = None,
) -> tuple[int, list[CleanableItem] | None]:
    """Validate the root path, scan, and report when nothing is found.

    ``docker`` is called only after the root path is valid, so an invalid
    path is reported without waiting on the Docker CLI.
    """
    root = resolve_root(args.path, renderer)
    if root is None:
        return 1, None

    renderer.scan_start(root)
    report = scan_tree(root, settings=config.scan_settings)
    get_logger().info(
        "scan root=%s found=%d permission_errors=%d",
        root,
        len(report.items),
        len(report.permission_errors),
    )
    if report.permission_errors:
        renderer.permission_warnings(report.permission_errors)

    if not report.items:
        if docker is not None:
            renderer.nothing_to_clean(docker=docker())
        else:
            renderer.nothing_to_clean()
        return 0, None

    return 0, report.items
