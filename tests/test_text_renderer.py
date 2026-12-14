"""Tests for color-gating and standardized formatting in TextRenderer."""

from __future__ import annotations

import io

from devklean.models import CleanableItem, CompressedDeletion, DeleteFailure, DeleteResult
from devklean.output.console import Console
from devklean.output.text import TextRenderer


def _piped_renderer() -> tuple[TextRenderer, io.StringIO]:
    stream = io.StringIO()
    return TextRenderer(console=Console(stream=stream, theme="default")), stream


def test_scan_summary_has_no_ansi_when_piped() -> None:
    renderer, stream = _piped_renderer()
    renderer.scan_summary([CleanableItem("/p/nm", "node_modules", 1024, "Node.js")])
    assert "\x1b[" not in stream.getvalue()


def test_deletion_result_has_no_ansi_when_piped_and_uses_symbols() -> None:
    renderer, stream = _piped_renderer()
    result = DeleteResult(deleted=("/p/nm",), failed=(), total_size=1024)
    renderer.deletion_result(result)
    out = stream.getvalue()
    assert "\x1b[" not in out
    assert "✓" in out


def test_deletion_result_says_moved_to_trash_not_freed() -> None:
    renderer, stream = _piped_renderer()
    result = DeleteResult(deleted=("/p/nm", "/p/venv"), failed=(), total_size=2048)
    renderer.deletion_result(result)
    out = stream.getvalue()
    assert "Moved 2 directories (~2.0 KB) to the trash." in out
    assert "Empty the trash to get the disk space back." in out
    assert "freed" not in out


def test_deletion_result_omits_trash_hint_when_nothing_moved() -> None:
    renderer, stream = _piped_renderer()
    result = DeleteResult(
        deleted=(),
        failed=(DeleteFailure(path="/p/x", error="permission denied"),),
        total_size=0,
    )
    renderer.deletion_result(result)
    assert "Empty the trash" not in stream.getvalue()


def test_deletion_result_describes_compressed_items_accurately() -> None:
    renderer, stream = _piped_renderer()
    result = DeleteResult(
        deleted=("/p/nm", "/p/venv", "/p/dist"),
        failed=(),
        total_size=3 * 1024 * 1024,
        compressed=(
            CompressedDeletion("/p/nm", 1024 * 1024, 300 * 1024),
            CompressedDeletion("/p/venv", 1024 * 1024, 212 * 1024),
        ),
    )
    renderer.deletion_result(result)
    out = stream.getvalue()
    assert "Cleaned 3 directories (~3.0 MB)." in out
    assert "1 moved to the trash as-is" in out
    assert "2 compressed: the originals were deleted" in out
    assert "(~512.0 KB in total) are in the trash" in out
    assert "Moved 3 directories" not in out


def test_deletion_result_single_compressed_item() -> None:
    renderer, stream = _piped_renderer()
    result = DeleteResult(
        deleted=("/p/nm",),
        failed=(),
        total_size=1024 * 1024,
        compressed=(CompressedDeletion("/p/nm", 1024 * 1024, 1024),),
    )
    renderer.deletion_result(result)
    out = stream.getvalue()
    assert "1 compressed: the original was deleted and its archive (~1.0 KB)" in out
    assert "as-is" not in out


def test_deletion_result_failure_uses_cross_symbol() -> None:
    renderer, stream = _piped_renderer()
    result = DeleteResult(
        deleted=(),
        failed=(DeleteFailure(path="/p/x", error="permission denied"),),
        total_size=0,
    )
    renderer.deletion_result(result)
    out = stream.getvalue()
    assert "✗" in out
    assert "permission denied" in out


def test_confirm_prompt_includes_count_and_size() -> None:
    renderer, _ = _piped_renderer()
    prompt = renderer.confirm_prompt(7, 880 * 1024 * 1024)
    assert "7" in prompt
    assert "880" in prompt  # formatted size shown


def test_no_color_env_disables_ansi_on_tty(monkeypatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")

    class _TTY(io.StringIO):
        def isatty(self) -> bool:
            return True

    stream = _TTY()
    renderer = TextRenderer(console=Console(stream=stream, theme="default"))
    renderer.scan_summary([CleanableItem("/p/nm", "node_modules", 1024, "Node.js")])
    assert "\x1b[" not in stream.getvalue()
