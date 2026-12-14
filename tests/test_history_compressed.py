"""History and restore output for items trashed as compressed archives (#15)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from argparse import Namespace
from io import StringIO
from pathlib import Path

from devklean.cli.commands.restore import run_restore
from devklean.deletion.history import build_history, compressed_items, extract_command
from devklean.deletion.metadata import (
    STATUS_PARTIAL,
    DeletionArchive,
    DeletionMetadataItem,
    DeletionMetadataRecord,
    StoredDeletionMetadata,
)
from devklean.output.console import Console
from devklean.output.history_payload import build_history_payload
from devklean.output.text import TextRenderer


def _stored(
    deletion_id: str,
    *,
    run_id: str | None = "run1",
    timestamp: str = "2026-07-01T10:00:00+00:00",
    archive: DeletionArchive | None = None,
    status: str = "deleted",
) -> StoredDeletionMetadata:
    record = DeletionMetadataRecord(
        schema_version=6,
        deletion_id=deletion_id,
        run_id=run_id,
        timestamp=timestamp,
        strategy="trash",
        item=DeletionMetadataItem(
            original_path=f"/work/{deletion_id}/node_modules",
            display_name="node_modules",
            size=1000,
        ),
        archive=archive,
        status=status,
    )
    return StoredDeletionMetadata(path=Path(f"/meta/{deletion_id}.json"), record=record)


GZ = DeletionArchive(
    path="/work/a/.node_modules-x1y2.tar.gz",
    format="gzip",
    original_size=1000,
    compressed_size=300,
)
ZST = DeletionArchive(path="/work/b/.node_modules-q9.tar.zst", format="zstd")


def _text(renderer_call) -> str:
    stream = StringIO()
    renderer_call(TextRenderer(console=Console(stream=stream)))
    return stream.getvalue()


def test_extract_command_per_format() -> None:
    assert extract_command("gzip", "a.tar.gz") == "tar -xzf a.tar.gz"
    assert extract_command("zstd", "a.tar.zst") == "tar --zstd -xf a.tar.zst"


def test_extract_command_quotes_names_with_spaces_and_metacharacters() -> None:
    assert extract_command("gzip", ".my cache-ab12.tar.gz") == "tar -xzf '.my cache-ab12.tar.gz'"
    assert extract_command("zstd", ".a;b-x.tar.zst") == "tar --zstd -xf '.a;b-x.tar.zst'"


def test_build_history_keeps_archive_details_per_item() -> None:
    ops = build_history([_stored("a", archive=GZ), _stored("b"), _stored("c", archive=ZST)])

    assert ops[0].compressed_count == 2
    names = {item.archive_name for item in ops[0].items if item.compressed}
    assert names == {".node_modules-x1y2.tar.gz", ".node_modules-q9.tar.zst"}


def test_compressed_items_lists_only_archives_newest_first() -> None:
    ops = build_history(
        [
            _stored("old", run_id="r1", timestamp="2026-07-01T10:00:00+00:00", archive=GZ),
            _stored("new", run_id="r2", timestamp="2026-07-02T10:00:00+00:00", archive=ZST),
            _stored("plain", run_id="r2", timestamp="2026-07-02T10:00:00+00:00"),
        ]
    )

    listed = compressed_items(ops)

    assert [item.archive_name for _, item in listed] == [
        ".node_modules-q9.tar.zst",
        ".node_modules-x1y2.tar.gz",
    ]


def test_history_payload_includes_items_and_archive() -> None:
    payload = build_history_payload(build_history([_stored("a", archive=GZ), _stored("b")]))

    op = payload["operations"][0]
    assert op["compressed_count"] == 1
    archived = [item for item in op["items"] if item["compressed"]]
    assert archived[0]["archive"] == {
        "name": ".node_modules-x1y2.tar.gz",
        "path": "/work/a/.node_modules-x1y2.tar.gz",
        "format": "gzip",
        "compressed": True,
        "original_size": 1000,
        "compressed_size": 300,
        "extract_command": "tar -xzf .node_modules-x1y2.tar.gz",
    }
    plain = [item for item in op["items"] if not item["compressed"]]
    assert plain[0]["archive"] is None


def test_text_history_shows_archived_column_and_hint() -> None:
    ops = build_history([_stored("a", archive=GZ), _stored("b")])

    out = _text(lambda r: r.history(ops, invalid_count=0))

    assert "ARCHIVED" in out
    assert "1 item went to the trash as a compressed archive" in out
    assert ".node_modules-x1y2.tar.gz" not in out


def test_text_history_verbose_lists_archive_name_and_extract_command() -> None:
    ops = build_history([_stored("a", archive=GZ), _stored("b")])

    out = _text(lambda r: r.history(ops, invalid_count=0, verbose=True))

    assert "/work/a/node_modules" in out
    assert "/work/b/node_modules" in out
    assert "in trash as .node_modules-x1y2.tar.gz" in out
    assert "tar -xzf .node_modules-x1y2.tar.gz" in out


def test_text_history_verbose_flags_partial_items() -> None:
    ops = build_history([_stored("a", archive=GZ, status=STATUS_PARTIAL)])

    out = _text(lambda r: r.history(ops, invalid_count=0, verbose=True))

    assert "still on disk" in out


def test_restore_help_lists_compressed_items() -> None:
    ops = build_history([_stored("a", archive=ZST)])

    out = _text(lambda r: r.restore_help(compressed_items(ops)))

    assert "look for .node_modules-q9.tar.zst in the trash" in out
    assert "tar --zstd -xf .node_modules-q9.tar.zst" in out
    assert "hidden files" in out


def test_restore_help_truncates_long_lists() -> None:
    records = [
        _stored(
            f"d{i}", run_id=f"r{i}", timestamp=f"2026-07-{i + 1:02d}T10:00:00+00:00", archive=GZ
        )
        for i in range(12)
    ]

    out = _text(lambda r: r.restore_help(compressed_items(build_history(records)), limit=10))

    assert "and 2 more" in out


def test_restore_without_compressed_history_keeps_generic_help(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    stream = StringIO()

    code = run_restore(Namespace(), TextRenderer(console=Console(stream=stream)), None)

    assert code == 0
    assert "Compressed items" not in stream.getvalue()


def _write_record(directory: Path, deletion_id: str, archive: dict | None) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    payload: dict = {
        "schema_version": 6,
        "deletion": {
            "id": deletion_id,
            "run_id": "run1",
            "timestamp": "2026-07-01T10:00:00+00:00",
            "strategy": "trash",
        },
        "item": {
            "original_path": f"/work/{deletion_id}/node_modules",
            "display_name": "node_modules",
            "size": 1000,
        },
        "status": "deleted",
    }
    if archive is not None:
        payload["archive"] = archive
    (directory / f"{deletion_id}.json").write_text(json.dumps(payload), encoding="utf-8")


def _run(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "XDG_DATA_HOME": str(tmp_path / "data")}
    return subprocess.run(
        [sys.executable, "-m", "devklean", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_cli_history_verbose_and_restore_read_stored_archives(tmp_path: Path) -> None:
    deletions = tmp_path / "data" / "devklean" / "deletions"
    _write_record(
        deletions,
        "a",
        {"path": "/work/a/.node_modules-x1y2.tar.gz", "format": "gzip", "compressed": True},
    )
    _write_record(deletions, "b", None)

    history = _run(tmp_path, "history", "--verbose")
    restore = _run(tmp_path, "restore")
    as_json = _run(tmp_path, "history", "--json")

    assert history.returncode == 0
    assert "tar -xzf .node_modules-x1y2.tar.gz" in history.stdout
    assert restore.returncode == 0
    assert "look for .node_modules-x1y2.tar.gz in the trash" in restore.stdout
    assert json.loads(as_json.stdout)["operations"][0]["compressed_count"] == 1
