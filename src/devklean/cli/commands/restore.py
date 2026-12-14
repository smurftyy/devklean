from __future__ import annotations

from typing import TYPE_CHECKING

from devklean.deletion.history import build_history, compressed_items
from devklean.deletion.metadata import MetadataManager

if TYPE_CHECKING:
    from devklean.output.text import TextRenderer


def run_restore(args, renderer: TextRenderer, config) -> int:
    """Explain how to recover deleted items from the native OS trash.

    devklean moves items to the operating system's own trash rather than
    deleting them, and the OS owns that trash — devklean cannot move items back
    programmatically. Recovery is done through the file manager's trash UI.

    Items cleaned with ``--compress`` reach the trash as archives, so the
    metadata store is read (never written) to list their archive names and
    the command that extracts each one.

    Text-only by design (human guidance), so it is always given a
    ``TextRenderer`` and never runs in JSON mode.
    """
    snapshot = MetadataManager().load_records()
    operations = build_history(snapshot.records)
    renderer.restore_help(compressed_items(operations))
    return 0
