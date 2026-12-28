"""MCP server definition: tool registration over :class:`DevkleanAdapter`.

This is the only module that imports the MCP SDK (``mcp`` on PyPI, installed by
the ``devklean[mcp]`` extra). Tool behaviour lives in the adapter; this module
adds tool metadata, maps adapter errors to tool errors the model can read, and
asks the user to confirm a clean when the client supports elicitation.

It deliberately has no ``from __future__ import annotations``: the SDK
evaluates tool signatures at registration, and the ``Resolve`` marker on
``clean`` refers to a function local to :func:`create_server`. The SDK needs
Python 3.10+, so PEP 604 unions are fine at runtime here.
"""

from typing import Annotated, Any

from mcp.server.mcpserver import Context, Elicit, ElicitationResult, MCPServer, Resolve
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from devklean._version import __version__
from devklean.ecosystems.bittensor.cli import doctor_report as bittensor_doctor_report
from devklean.ecosystems.bittensor.cli import scan_report as bittensor_scan_report
from devklean.formatting import format_size
from devklean.mcp.adapter import (
    DEFAULT_HISTORY_LIMIT,
    MAX_HISTORY_LIMIT,
    CleanRefusedError,
    DevkleanAdapter,
)
from devklean.mcp.registry import ScanNotFoundError
from devklean.mcp.roots import ScopeError

SERVER_NAME = "devklean"

INSTRUCTIONS = (
    "devklean finds regenerable development artifacts (node_modules, .venv, "
    "__pycache__, build caches and similar) and moves them to the system trash. "
    "Call scan first; it returns a scan_id and an item_id for each directory. "
    "Use explain or analyze to judge whether an item is safe to remove. clean only "
    "accepts item_ids from a recent scan; it is a dry run unless dry_run is false "
    "and confirm is true. Show the user what will be moved and get their approval "
    "before a real clean. Items go to the trash, never permanent deletion."
)

BITTENSOR_INSTRUCTIONS = (
    " bittensor_scan reports Bittensor clutter (SDK and btcli caches, logs, "
    "subtensor builds, local chain data, pm2 logs, subtensor Docker images and "
    "volumes) and "
    "the wallets it protects. bittensor_doctor checks wallets for key files other "
    "users can read or change and for an unencrypted coldkey. Both are read-only: "
    "tell the user to run `devklean-bt clean` or the suggested fixes in a terminal."
)

_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

PathArg = Annotated[
    str,
    Field(
        description=(
            "Directory to inspect. Absolute, or relative to the first allowed root. "
            "Must be inside the server's allowed roots."
        )
    ),
]


class CleanConfirmation(BaseModel):
    """Form shown to the user before items are moved to the trash."""

    move_to_trash: bool = Field(
        default=False,
        description="Move the listed directories to the trash.",
    )


def _guard(func: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return func(*args, **kwargs)
    except (ScopeError, ScanNotFoundError, CleanRefusedError, ValueError) as exc:
        raise ToolError(str(exc)) from exc


def _client_supports_form_elicitation(ctx: Context) -> bool:
    try:
        capabilities = ctx.client_capabilities
    except Exception:
        return False
    elicitation = capabilities.elicitation if capabilities is not None else None
    return elicitation is not None and (elicitation.form is not None or elicitation.url is None)


def create_server(adapter: DevkleanAdapter, *, bittensor: bool = False) -> MCPServer:
    """Build an MCP server whose tools call ``adapter``.

    With ``bittensor``, also register the read-only ``bittensor_scan`` tool.
    """
    server = MCPServer(
        SERVER_NAME,
        title="devklean",
        instructions=INSTRUCTIONS + (BITTENSOR_INSTRUCTIONS if bittensor else ""),
        version=__version__,
        website_url="https://github.com/smurftyy/devklean",
    )

    @server.tool(title="Scan for development artifacts", annotations=_READ_ONLY)
    def scan(path: PathArg) -> dict[str, Any]:
        """Find cleanable development artifacts under a directory.

        Returns each directory with its size, artifact type, regenerate command and
        an item_id, plus a scan_id. Pass the scan_id and item_ids to clean. Ids
        expire after a few minutes. Nothing is changed on disk.
        """
        return _guard(adapter.scan, path)

    @server.tool(title="Explain a directory", annotations=_READ_ONLY)
    def explain(path: PathArg) -> dict[str, Any]:
        """Explain what an artifact directory is and how to regenerate it.

        Returns the ecosystem, the tool that generates it, the regenerate command,
        a risk tier and a confidence value from devklean's fixed signature registry.
        Unrecognized directories get no verdict.
        """
        return _guard(adapter.explain, path)

    @server.tool(title="Analyze workspace health", annotations=_READ_ONLY)
    def analyze(path: PathArg) -> dict[str, Any]:
        """Analyze artifacts under a directory and score workspace health.

        Splits artifacts into recognized and unrecognized, estimates how stale each
        project is, flags conflicting lockfiles and returns a 0-100 health score
        with the formula and inputs used. Nothing is changed on disk.
        """
        return _guard(adapter.analyze, path)

    @server.tool(title="Check devklean metadata", annotations=_READ_ONLY)
    def doctor() -> dict[str, Any]:
        """Check devklean's deletion-metadata store for corrupt records.

        Read-only: reports problems but never removes records. The user can repair
        them with `devklean doctor` in a terminal.
        """
        return _guard(adapter.doctor)

    @server.tool(title="Show cleanup history", annotations=_READ_ONLY)
    def history(
        limit: Annotated[
            int,
            Field(
                ge=1,
                le=MAX_HISTORY_LIMIT,
                description="Maximum number of operations to return, newest first.",
            ),
        ] = DEFAULT_HISTORY_LIMIT,
    ) -> dict[str, Any]:
        """List previous devklean cleanup operations, newest first."""
        return _guard(adapter.history, limit)

    if bittensor:

        @server.tool(title="Scan for Bittensor clutter", annotations=_READ_ONLY)
        def bittensor_scan(
            docker: Annotated[
                bool,
                Field(description="Also ask Docker for subtensor images and volumes."),
            ] = True,
        ) -> dict[str, Any]:
            """Report Bittensor clutter in the user's home and the allowed roots.

            Looks at ~/.bittensor, the SDK and btcli caches, Hugging Face models,
            subtensor builds and local chain data under the allowed roots, and
            subtensor Docker images and volumes. Each finding has a rule, an action
            (clean, opt_in, report or protected), a risk and a size. Wallets are
            listed as protected. Nothing is changed on disk; the user cleans with
            `devklean-bt clean` in a terminal.
            """
            return bittensor_scan_report(roots=adapter.roots.roots, docker=docker)

        @server.tool(title="Check Bittensor wallet safety", annotations=_READ_ONLY)
        def bittensor_doctor() -> dict[str, Any]:
            """Check the user's Bittensor wallets for unsafe settings.

            Reports private key files that other users can read or change, public
            key files or wallet directories that other users can change, an
            unencrypted coldkey, wallets inside a Git repository, and free disk
            space for a node. ``status`` is ``ok``, ``warnings`` or ``incomplete``;
            ``incomplete`` means part of a wallet could not be checked, so it is
            not a clean result. ``tools`` lists installed tool versions against
            the versions the rules were checked against. Key contents are never
            returned. Nothing is changed; each warning carries a fix for the user
            to run.
            """
            return bittensor_doctor_report()

    def ask_user_to_confirm(
        scan_id: str,
        item_ids: list[str],
        dry_run: bool,
        confirm: bool,
        ctx: Context,
    ) -> Elicit[CleanConfirmation] | None:
        """Ask the user to approve a real clean, when the client can ask.

        Returns ``None`` (nothing to ask) for dry runs, for calls the tool body
        will refuse anyway, and for clients without form elicitation; those
        rely on ``confirm`` and the client's own approval of destructive tools.
        The question is built from scan-time data only, so it reads the same
        on every round of a multi-round call.
        """
        if dry_run or not confirm or not _client_supports_form_elicitation(ctx):
            return None
        try:
            items = adapter.describe(scan_id, item_ids)
        except (ScanNotFoundError, CleanRefusedError):
            return None  # the tool body reports the error
        total = sum(item["size"] for item in items)
        listing = "\n".join(f"- {item['path']} ({item['formatted_size']})" for item in items)
        noun = "directory" if len(items) == 1 else "directories"
        return Elicit(
            message=(
                f"Move {len(items)} {noun} (about {format_size(total)}) to the trash? "
                f"They can be restored from the trash.\n{listing}"
            ),
            schema=CleanConfirmation,
        )

    @server.tool(
        title="Move artifacts to the trash",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    def clean(
        scan_id: Annotated[str, Field(description="The scan_id returned by scan.")],
        item_ids: Annotated[
            list[str],
            Field(min_length=1, description="item_ids from that scan to move to the trash."),
        ],
        approval: Annotated[ElicitationResult[CleanConfirmation], Resolve(ask_user_to_confirm)],
        dry_run: Annotated[
            bool,
            Field(description="When true (the default), only report what would be moved."),
        ] = True,
        confirm: Annotated[
            bool,
            Field(
                description=(
                    "Must be true for a real clean (dry_run false). Set it only after "
                    "the user has approved the exact items."
                )
            ),
        ] = False,
        compress: Annotated[
            bool,
            Field(
                description=(
                    "Compress each directory into an archive before moving it to the "
                    "trash, so it can be restored in less space."
                )
            ),
        ] = False,
    ) -> dict[str, Any]:
        """Move directories from a recent scan to the system trash.

        Accepts only item_ids from a scan_id returned by scan, never raw paths.
        Every item is checked again before anything moves: it must still exist,
        stay inside the allowed roots, not be protected or a symbolic link, and
        not have grown much since the scan. If any check fails, nothing is moved.
        Items always go to the trash and can be restored; there is no permanent
        deletion. Dry run by default.
        """
        plan = _guard(adapter.clean, scan_id, item_ids, dry_run=True, compress=compress)
        if dry_run:
            return plan

        if not confirm:
            raise ToolError(
                "Nothing was moved. A real clean needs confirm=true, set only after the "
                "user has approved these items: "
                + ", ".join(item["path"] for item in plan["items"])
            )

        if approval.action != "accept":
            raise ToolError("The user did not approve the clean. Nothing was moved.")
        answer = approval.data
        if answer is not None and not answer.move_to_trash:
            raise ToolError("The user did not approve the clean. Nothing was moved.")

        return _guard(adapter.clean, scan_id, item_ids, dry_run=False, compress=compress)

    return server
