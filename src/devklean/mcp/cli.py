"""``devklean-mcp`` entry point: start the MCP server over stdio.

Kept free of MCP SDK imports at module level so that an unsupported Python
version or a missing ``devklean[mcp]`` extra produces a clear message instead
of a traceback.
"""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from devklean._version import __version__
from devklean.mcp.adapter import DEFAULT_MAX_BYTES, DEFAULT_MAX_ITEMS
from devklean.mcp.registry import DEFAULT_SCAN_TTL_SECONDS

MIN_PYTHON = (3, 10)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="devklean-mcp",
        description=(
            "Run devklean as a Model Context Protocol server over stdio. Tools only "
            "read and clean inside the allowed roots."
        ),
    )
    parser.add_argument(
        "--root",
        action="append",
        dest="roots",
        metavar="DIR",
        help="Directory the server may scan and clean (repeatable). Default: your home directory.",
    )
    parser.add_argument(
        "--max-items",
        type=int,
        default=DEFAULT_MAX_ITEMS,
        help=f"Maximum items per clean call (default: {DEFAULT_MAX_ITEMS}).",
    )
    parser.add_argument(
        "--max-gb",
        type=float,
        default=DEFAULT_MAX_BYTES / 1024**3,
        help="Maximum total size per clean call, in GiB (default: %(default)g).",
    )
    parser.add_argument(
        "--scan-ttl",
        type=int,
        default=DEFAULT_SCAN_TTL_SECONDS,
        help="Seconds a scan_id stays valid (default: %(default)s).",
    )
    parser.add_argument(
        "--bittensor",
        action="store_true",
        help=(
            "Also offer the read-only bittensor_scan tool. It reports Bittensor caches, "
            "logs and wallets in your home directory, subtensor builds under the allowed "
            "roots, and subtensor Docker images and volumes. It changes nothing."
        ),
    )
    parser.add_argument("--version", action="version", version=f"devklean-mcp {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if sys.version_info < MIN_PYTHON:
        print(
            "devklean-mcp: the MCP server needs Python 3.10 or newer (the MCP SDK's "
            f"minimum); this is Python {sys.version_info.major}.{sys.version_info.minor}. "
            "The devklean CLI itself still works on this interpreter.",
            file=sys.stderr,
        )
        return 2

    if args.max_items < 1 or args.max_gb <= 0 or args.scan_ttl < 1:
        print(
            "devklean-mcp: --max-items, --max-gb and --scan-ttl must be positive.", file=sys.stderr
        )
        return 2

    try:
        from devklean.mcp.server import create_server
    except ImportError as exc:
        print(
            "devklean-mcp: the MCP SDK is not installed. Install it with:\n"
            '    pip install "devklean[mcp]"\n'
            f"({exc})",
            file=sys.stderr,
        )
        return 2

    from devklean.mcp.adapter import CleanLimits, DevkleanAdapter
    from devklean.mcp.registry import ScanRegistry
    from devklean.mcp.roots import AllowedRoots, ScopeError

    try:
        roots = AllowedRoots(args.roots) if args.roots else AllowedRoots.default()
    except ScopeError as exc:
        print(f"devklean-mcp: {exc}", file=sys.stderr)
        return 2

    adapter = DevkleanAdapter(
        roots,
        registry=ScanRegistry(ttl_seconds=args.scan_ttl),
        limits=CleanLimits(max_items=args.max_items, max_bytes=int(args.max_gb * 1024**3)),
    )
    create_server(adapter, bittensor=args.bittensor).run("stdio")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
