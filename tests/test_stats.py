"""Tests for `devklean stats` (#28)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path

import pytest

from devklean.deletion.metadata import (
    STATUS_PARTIAL,
    DeletionArchive,
    DeletionMetadataItem,
    DeletionMetadataRecord,
    StoredDeletionMetadata,
)
from devklean.deletion.stats import compute_stats, filter_since, parse_since
from devklean.output.console import Console
from devklean.output.json import JsonRenderer
from devklean.output.text import TextRenderer

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def _stored(
    deletion_id: str,
    *,
    run_id: str | None = "run1",
    timestamp: str = "2026-12-01T10:00:00+00:00",
    name: str = "Node.js",
    size: int = 100,
    archive: DeletionArchive | None = None,
    status: str = "deleted",
) -> StoredDeletionMetadata:
    record = DeletionMetadataRecord(
        schema_version=6,
        deletion_id=deletion_id,
        run_id=run_id,
        timestamp=timestamp,
        strategy="trash",
        item=DeletionMetadataItem(original_path=f"/w/{deletion_id}", display_name=name, size=size),
        archive=archive,
        status=status,
    )
    return StoredDeletionMetadata(path=Path(f"/meta/{deletion_id}.json"), record=record)


def test_parse_since_relative_windows() -> None:
    assert parse_since("7d", now=NOW) == NOW - timedelta(days=7)
    assert parse_since("2w", now=NOW) == NOW - timedelta(weeks=2)
    assert parse_since("12h", now=NOW) == NOW - timedelta(hours=12)


def test_parse_since_iso_values_become_utc() -> None:
    parsed = parse_since("2026-11-01T00:00:00+01:00")
    assert parsed == datetime(2026, 10, 31, 23, 0, tzinfo=timezone.utc)
    assert parse_since("2026-11-01").tzinfo is not None


@pytest.mark.parametrize("suffix", ["Z", "z"])
def test_parse_since_accepts_utc_z_suffix(suffix: str) -> None:
    assert parse_since(f"2026-11-01T09:30:00{suffix}") == datetime(
        2026, 11, 1, 9, 30, tzinfo=timezone.utc
    )


@pytest.mark.parametrize("value", ["", "soon", "7", "7y", "-3d"])
def test_parse_since_rejects_invalid_values(value: str) -> None:
    with pytest.raises(ValueError):
        parse_since(value)


def test_compute_stats_empty_history() -> None:
    stats = compute_stats(())

    assert (stats.operation_count, stats.item_count, stats.reclaimed_size) == (0, 0, 0)
    assert stats.by_type == ()


def test_compute_stats_mixed_artifact_types() -> None:
    gz = DeletionArchive(path="/w/.a.tar.gz", format="gzip", compressed_size=40)
    records = [
        _stored("a", run_id="r1", size=500, archive=gz),
        _stored("b", run_id="r1", name="Python venv", size=300),
        _stored("c", run_id="r2", size=200, status=STATUS_PARTIAL),
        _stored("d", run_id=None, name="Python venv", size=50),
        _stored("e", run_id=None, name="Rust target", size=50),
    ]

    stats = compute_stats(records)

    assert stats.operation_count == 4  # r1, r2 and two legacy records
    assert stats.item_count == 5
    # The partial record "c" left its original on disk, so its 200 bytes are
    # not reclaimed; it still counts as an item and towards its type's count.
    assert stats.reclaimed_size == 900
    assert stats.compressed_count == 1
    assert stats.archive_size == 40
    assert stats.partial_count == 1
    assert [(t.name, t.item_count, t.size) for t in stats.by_type] == [
        ("Node.js", 2, 500),
        ("Python venv", 2, 350),
        ("Rust target", 1, 50),
    ]


def test_filter_since_drops_old_and_unparseable_records() -> None:
    records = [
        _stored("old", timestamp="2026-11-01T00:00:00+00:00"),
        _stored("new", timestamp="2026-12-10T00:00:00+00:00"),
        _stored("bad", timestamp="not-a-time"),
    ]

    kept = filter_since(records, NOW - timedelta(days=7))

    assert [s.record.deletion_id for s in kept] == ["new"]


def test_text_stats_shows_window_column_and_breakdown(utc_timezone) -> None:
    all_time = compute_stats([_stored("a", size=100), _stored("b", run_id="r2", size=50)])
    window = compute_stats([_stored("b", run_id="r2", size=50)])
    stream = StringIO()

    TextRenderer(console=Console(stream=stream)).stats(
        all_time, window, datetime(2026, 12, 1, tzinfo=timezone.utc), invalid_count=0
    )

    out = stream.getvalue()
    assert "ALL TIME" in out
    assert "SINCE 2026-12-01" in out
    assert "By artifact type (since 2026-12-01)" in out
    assert "Space reclaimed" in out


def test_text_stats_empty_history_and_corrupt_note() -> None:
    stream = StringIO()

    TextRenderer(console=Console(stream=stream)).stats(
        compute_stats(()), None, None, invalid_count=2
    )

    out = stream.getvalue()
    assert "No cleanup history yet" in out
    assert "2 corrupt" in out
    assert "doctor" in out


def test_json_stats_payload() -> None:
    stream = StringIO()
    stats = compute_stats([_stored("a", size=100)])

    JsonRenderer(stream=stream).stats(stats, None, None, invalid_count=1)

    payload = json.loads(stream.getvalue())
    assert payload["version"] == "1.0"
    assert payload["all_time"]["item_count"] == 1
    assert payload["all_time"]["by_type"][0] == {
        "name": "Node.js",
        "item_count": 1,
        "size": 100,
        "formatted_size": "100.0 B",
    }
    assert payload["window"] is None
    assert payload["since"] is None
    assert payload["skipped_corrupt_records"] == 1


def _run(tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "XDG_DATA_HOME": str(tmp_path / "data")}
    return subprocess.run(
        [sys.executable, "-m", "devklean", "stats", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _write(directory: Path, deletion_id: str, timestamp: str, size: int) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 6,
        "deletion": {
            "id": deletion_id,
            "run_id": deletion_id,
            "timestamp": timestamp,
            "strategy": "trash",
        },
        "item": {"original_path": f"/w/{deletion_id}", "display_name": "Node.js", "size": size},
        "status": "deleted",
    }
    (directory / f"{deletion_id}.json").write_text(json.dumps(payload), encoding="utf-8")


def test_cli_stats_json_with_since_and_corrupt_record(tmp_path: Path) -> None:
    deletions = tmp_path / "data" / "devklean" / "deletions"
    recent = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    _write(deletions, "old", "2020-01-01T00:00:00+00:00", 100)
    _write(deletions, "new", recent, 50)
    (deletions / "broken.json").write_text("{not json", encoding="utf-8")

    result = _run(tmp_path, "--since", "7d", "--json")

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["all_time"]["reclaimed_size"] == 150
    assert payload["window"]["reclaimed_size"] == 50
    assert payload["skipped_corrupt_records"] == 1


def test_cli_stats_empty_store(tmp_path: Path) -> None:
    result = _run(tmp_path)

    assert result.returncode == 0
    assert "No cleanup history yet" in result.stdout


def test_cli_stats_invalid_since_exits_2(tmp_path: Path) -> None:
    result = _run(tmp_path, "--since", "soon")

    assert result.returncode == 2
    assert "invalid --since" in result.stderr
