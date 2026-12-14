from __future__ import annotations

import sys

from devklean.config.models import AppConfig
from devklean.deletion.metadata import MetadataManager
from devklean.deletion.stats import compute_stats, filter_since, parse_since
from devklean.output.base import Renderer


def run_stats(args, renderer: Renderer, config: AppConfig) -> int:
    """Summarise cleanup activity from the deletion metadata store."""
    since = None
    since_text = getattr(args, "since", None)
    if since_text:
        try:
            since = parse_since(since_text)
        except ValueError as exc:
            print(f"devklean stats: {exc}", file=sys.stderr)
            return 2

    snapshot = MetadataManager().load_records()
    all_time = compute_stats(snapshot.records)
    window = compute_stats(filter_since(snapshot.records, since)) if since is not None else None
    renderer.stats(all_time, window, since, snapshot.invalid_count)
    return 0
