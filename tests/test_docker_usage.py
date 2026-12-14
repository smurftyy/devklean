"""Read-only Docker disk-usage reporting (#31). The Docker CLI is always mocked."""

from __future__ import annotations

import json
import subprocess
from argparse import Namespace
from io import StringIO

import pytest

from devklean.cli.commands.doctor import run_doctor
from devklean.config.manager import ConfigManager
from devklean.config.models import AppConfig, DefaultsConfig
from devklean.docker_usage import (
    STATUS_DAEMON_UNAVAILABLE,
    STATUS_DISABLED,
    STATUS_ERROR,
    STATUS_NOT_INSTALLED,
    STATUS_OK,
    STATUS_TIMEOUT,
    DockerReport,
    DockerUsageRow,
    parse_human_size,
    parse_system_df,
    query_docker_usage,
)
from devklean.output.console import Console
from devklean.output.scan_payload import build_scan_payload
from devklean.output.text import TextRenderer

# Shape produced by `docker system df --format json` (one object per line).
SAMPLE = "\n".join(
    json.dumps(row)
    for row in (
        {
            "Active": "2",
            "Reclaimable": "1.2GB (40%)",
            "Size": "3GB",
            "TotalCount": "5",
            "Type": "Images",
        },
        {
            "Active": "1",
            "Reclaimable": "0B",
            "Size": "12.5kB",
            "TotalCount": "1",
            "Type": "Containers",
        },
        {
            "Active": "0",
            "Reclaimable": "0B (0%)",
            "Size": "0B",
            "TotalCount": "0",
            "Type": "Local Volumes",
        },
        {
            "Active": "0",
            "Reclaimable": "512MB",
            "Size": "512MB",
            "TotalCount": "14",
            "Type": "Build Cache",
        },
    )
)


def _completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess(
        args=["docker"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def _query(**kwargs) -> DockerReport:
    kwargs.setdefault("find_docker", lambda: "/usr/bin/docker")
    return query_docker_usage(**kwargs)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0B", 0),
        ("12.5kB", 12_500),
        ("3GB", 3_000_000_000),
        ("1.2GB (40%)", 1_200_000_000),
        ("1.235TB", 1_235_000_000_000),
    ],
)
def test_parse_human_size(text: str, expected: int) -> None:
    assert parse_human_size(text) == expected


def test_parse_human_size_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        parse_human_size("lots")


def test_parse_system_df_rows() -> None:
    rows = parse_system_df(SAMPLE)

    assert [r.type for r in rows] == ["Images", "Containers", "Local Volumes", "Build Cache"]
    assert rows[0] == DockerUsageRow("Images", 5, 2, 3_000_000_000, 1_200_000_000)


def test_query_available_uses_json_format_and_timeout() -> None:
    calls = []

    def runner(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return _completed(stdout=SAMPLE)

    report = _query(runner=runner, timeout=3)

    assert report.status == STATUS_OK
    assert report.total_reclaimable == 1_712_000_000
    cmd, kwargs = calls[0]
    assert cmd == ["/usr/bin/docker", "system", "df", "--format", "json"]
    assert kwargs["timeout"] == 3
    assert kwargs["check"] is False


def test_query_not_installed_never_runs_anything() -> None:
    def runner(*args, **kwargs):
        raise AssertionError("must not run docker")

    report = query_docker_usage(runner=runner, find_docker=lambda: None)

    assert report.status == STATUS_NOT_INSTALLED


def test_query_disabled_never_looks_for_docker() -> None:
    def find():
        raise AssertionError("must not look for docker")

    assert query_docker_usage(enabled=False, find_docker=find).status == STATUS_DISABLED


def test_query_daemon_down() -> None:
    report = _query(
        runner=lambda *a, **k: _completed(
            stderr="Cannot connect to the Docker daemon. Is the docker daemon running?",
            returncode=1,
        )
    )

    assert report.status == STATUS_DAEMON_UNAVAILABLE
    assert "daemon" in report.message


def test_query_timeout() -> None:
    def runner(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    assert _query(runner=runner).status == STATUS_TIMEOUT


def test_query_unexpected_output_is_an_error_not_a_crash() -> None:
    report = _query(runner=lambda *a, **k: _completed(stdout="TYPE TOTAL\nImages 5\n"))

    assert report.status == STATUS_ERROR


def test_scan_payload_includes_docker_key_only_when_reporting_ran() -> None:
    ok = DockerReport(status=STATUS_OK, rows=parse_system_df(SAMPLE))

    with_docker = build_scan_payload("/root", [], docker=ok)
    absent = build_scan_payload("/root", [], docker=DockerReport(status=STATUS_NOT_INSTALLED))
    disabled = build_scan_payload("/root", [], docker=DockerReport(status=STATUS_DISABLED))

    assert with_docker["docker"]["status"] == "ok"
    assert with_docker["docker"]["restorable"] is False
    assert with_docker["docker"]["summary"]["total_reclaimable"] == 1_712_000_000
    assert with_docker["summary"]["total_size"] == 0  # never mixed into cleanable totals
    assert absent["docker"]["status"] == "not_installed"
    assert "docker" not in disabled
    assert "docker" not in build_scan_payload("/root", [])


def test_text_docker_section_only_when_available() -> None:
    stream = StringIO()
    renderer = TextRenderer(console=Console(stream=stream))

    renderer.docker_usage(DockerReport(status=STATUS_DAEMON_UNAVAILABLE))
    assert stream.getvalue() == ""

    renderer.docker_usage(DockerReport(status=STATUS_OK, rows=parse_system_df(SAMPLE)))
    out = stream.getvalue()
    assert "Build Cache" in out
    assert "not restorable" in out


def test_doctor_reports_docker_availability(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    stream = StringIO()
    config = AppConfig(targets={}, defaults=DefaultsConfig())

    assert (
        run_doctor(Namespace(yes=False), TextRenderer(console=Console(stream=stream)), config) == 0
    )

    assert "Docker: CLI not found" in stream.getvalue()


def test_config_can_disable_docker(tmp_path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text("[defaults]\ndocker = false\n", encoding="utf-8")

    manager = ConfigManager(config_path=cfg, project_dir=tmp_path)
    result = manager.load_full()

    assert result.config.defaults.docker is False
    assert not any("docker" in warning for warning in result.warnings)


def test_scan_reports_invalid_path_without_querying_docker(tmp_path, monkeypatch) -> None:
    from devklean.cli.commands import scan as scan_module

    calls: list[bool] = []

    def fake_query(*, enabled: bool = True, **_: object) -> DockerReport:
        calls.append(enabled)
        return DockerReport(status=STATUS_DAEMON_UNAVAILABLE)

    monkeypatch.setattr(scan_module, "query_docker_usage", fake_query)
    config = AppConfig(targets={}, defaults=DefaultsConfig())
    stream = StringIO()
    renderer = TextRenderer(console=Console(stream=stream))

    missing = tmp_path / "missing"
    assert scan_module.run_scan(Namespace(path=str(missing), json=False), renderer, config) == 1
    assert calls == []

    empty = tmp_path / "empty"
    empty.mkdir()
    assert scan_module.run_scan(Namespace(path=str(empty), json=False), renderer, config) == 0
    assert calls == [True]
