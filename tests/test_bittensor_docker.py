"""Devklean BT: read-only report of subtensor Docker images and volumes."""

from __future__ import annotations

import io
import json
import subprocess

import pytest

from bittensor_helpers import ENV_VARS, make_home
from devklean.ecosystems.base import Action
from devklean.ecosystems.bittensor import docker as bt_docker
from devklean.ecosystems.bittensor.cli import run

# Shaped like `docker system df -v --format "{{json .}}"` (Docker CLI
# formatter/disk_usage.go): one object, string sizes, comma-joined labels.
DF_OUTPUT = json.dumps(
    {
        "Images": [
            {"Repository": "ghcr.io/raofoundation/subtensor", "Tag": "latest", "Size": "1.2GB"},
            {
                "Repository": "ghcr.io/raofoundation/subtensor-localnet",
                "Tag": "devnet",
                "Size": "850MB",
            },
            {"Repository": "ghcr.io/opentensor/subtensor", "Tag": "v2.0.4", "Size": "700MB"},
            {"Repository": "postgres", "Tag": "16", "Size": "400MB"},
            {"Repository": "<none>", "Tag": "<none>", "Size": "10MB"},
        ],
        "Containers": [],
        "Volumes": [
            {
                "Name": "subtensor_mainnet-lite-volume",
                "Labels": "com.docker.compose.project=subtensor,"
                "com.docker.compose.volume=mainnet-lite-volume",
                "Links": "1",
                "Size": "120.5GB",
            },
            {
                "Name": "renamed",
                "Labels": "com.docker.compose.volume=subtensor-alice",
                "Links": "0",
                "Size": "2GB",
            },
            {"Name": "subtensor-localnet-data", "Labels": "", "Links": "0", "Size": "N/A"},
            {"Name": "myapp_db", "Labels": "", "Links": "1", "Size": "5GB"},
        ],
        "BuildCache": [],
    }
)


def _fake_run(stdout: str = DF_OUTPUT, returncode: int = 0, stderr: str = ""):
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, returncode, stdout=stdout, stderr=stderr)

    runner.calls = calls  # type: ignore[attr-defined]
    return runner


@pytest.fixture
def docker_present(monkeypatch):
    monkeypatch.setattr("devklean.docker_usage._find_docker", lambda: "/usr/bin/docker")


def test_parse_matches_subtensor_images_and_volumes():
    findings = bt_docker.parse(DF_OUTPUT)
    images = {f.path: f for f in findings if f.rule_id == "bt.docker-image"}
    volumes = {f.path: f for f in findings if f.rule_id == "bt.docker-volume"}
    assert set(images) == {
        "docker://image/ghcr.io/raofoundation/subtensor:latest",
        "docker://image/ghcr.io/raofoundation/subtensor-localnet:devnet",
        "docker://image/ghcr.io/opentensor/subtensor:v2.0.4",
    }
    assert set(volumes) == {
        "docker://volume/subtensor_mainnet-lite-volume",
        "docker://volume/renamed",
        "docker://volume/subtensor-localnet-data",
    }
    assert images["docker://image/ghcr.io/raofoundation/subtensor:latest"].size == 1_200_000_000
    assert volumes["docker://volume/subtensor-localnet-data"].size == 0  # "N/A"
    assert all(f.action is Action.REPORT for f in findings)


def test_synced_chain_volumes_are_high_risk():
    volumes = {f.path: f for f in bt_docker.parse(DF_OUTPUT) if f.rule_id == "bt.docker-volume"}
    assert volumes["docker://volume/subtensor_mainnet-lite-volume"].risk.value == "high"
    assert volumes["docker://volume/renamed"].risk.value == "medium"
    assert "long time to sync" in volumes["docker://volume/subtensor_mainnet-lite-volume"].reason


def test_parse_tolerates_missing_sections():
    assert bt_docker.parse('{"Images": null, "Volumes": null}') == []


def test_parse_rejects_non_object():
    with pytest.raises(ValueError):
        bt_docker.parse("[]")


def test_docker_findings_runs_verbose_df(docker_present):
    runner = _fake_run()
    findings, note = bt_docker.docker_findings(runner=runner)
    assert note == ""
    assert len(findings) == 6
    assert runner.calls == [["/usr/bin/docker", "system", "df", "-v", "--format", "{{json .}}"]]


def test_docker_findings_without_docker():
    findings, note = bt_docker.docker_findings(runner=_fake_run())
    assert findings == [] and note == "Docker is not installed"


@pytest.mark.parametrize(
    ("runner_kwargs", "expected"),
    [
        ({"returncode": 1, "stderr": "Cannot connect to the Docker daemon\n"}, "Cannot connect"),
        ({"stdout": "not json"}, "unexpected output"),
    ],
)
def test_docker_findings_failures_become_a_note(docker_present, runner_kwargs, expected):
    findings, note = bt_docker.docker_findings(runner=_fake_run(**runner_kwargs))
    assert findings == [] and expected in note


def test_docker_findings_timeout(docker_present):
    def slow(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    findings, note = bt_docker.docker_findings(runner=slow, timeout=3)
    assert findings == [] and "3s" in note


# --- CLI ---------------------------------------------------------------------


@pytest.fixture
def home(monkeypatch, tmp_path):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.setenv("NO_COLOR", "1")
    return make_home(tmp_path)


def _scan(argv, home):
    out, err = io.StringIO(), io.StringIO()
    code = run(argv, home=str(home), out=out, err=err, input_fn=lambda _p: "n")
    return code, out.getvalue()


def test_scan_includes_docker_report(home, docker_present, monkeypatch):
    monkeypatch.setattr(bt_docker.subprocess, "run", _fake_run())
    code, out = _scan(["scan", "--json"], home)
    payload = json.loads(out)
    assert code == 0
    assert payload["docker"] == {"checked": True, "note": ""}
    rules = [f["rule_id"] for f in payload["findings"]]
    assert rules.count("bt.docker-image") == 3 and rules.count("bt.docker-volume") == 3
    assert payload["totals"]["report"] >= 120_500_000_000
    # Docker items are reported, never offered for cleaning.
    assert payload["totals"]["clean"] < 1_000_000


def test_scan_no_docker_skips_the_call(home, docker_present, monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("docker must not be called")

    monkeypatch.setattr(bt_docker.subprocess, "run", fail)
    code, out = _scan(["scan", "--json", "--no-docker"], home)
    assert code == 0
    assert json.loads(out)["docker"] == {"checked": False, "note": "skipped with --no-docker"}


def test_scan_text_mentions_unavailable_daemon(home, docker_present, monkeypatch):
    monkeypatch.setattr(
        bt_docker.subprocess, "run", _fake_run(returncode=1, stderr="daemon not running")
    )
    code, out = _scan(["scan"], home)
    assert code == 0
    assert "Docker images and volumes were not checked: daemon not running." in out


def test_scan_text_is_silent_without_docker(home):
    code, out = _scan(["scan"], home)
    assert code == 0 and "Docker" not in out


def test_clean_never_calls_docker(home, docker_present, monkeypatch, fake_trash):
    def fail(*args, **kwargs):
        raise AssertionError("docker must not be called")

    monkeypatch.setattr(bt_docker.subprocess, "run", fail)
    out, err = io.StringIO(), io.StringIO()
    code = run(["clean", "--dry-run"], home=str(home), out=out, err=err, input_fn=lambda _p: "n")
    assert code == 0
