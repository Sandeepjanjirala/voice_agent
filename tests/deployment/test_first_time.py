"""First-time orchestration using temporary configuration and mocked host commands."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    SPEC = importlib.util.spec_from_file_location(
        "first_time", ROOT / "scripts/first_time.py"
    )
    setup = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(setup)
finally:
    sys.path.pop(0)

SHA = "a" * 40


@pytest.fixture
def host(tmp_path, monkeypatch):
    (tmp_path / "deploy").mkdir()
    monkeypatch.setattr(setup, "ROOT", tmp_path)
    monkeypatch.setattr(setup.sys, "platform", "linux")
    monkeypatch.delenv("VAANI_ENV_FILE", raising=False)
    monkeypatch.setattr(setup.shutil, "which", lambda name: "/usr/bin/" + name)
    calls = []

    def fake_run(*args, capture=False):
        calls.append(args)
        return subprocess.CompletedProcess(
            args, 0, SHA if args == ("git", "rev-parse", "HEAD") else "", ""
        )

    monkeypatch.setattr(setup, "run", fake_run)
    return tmp_path, calls


def prepare():
    return setup.main(["prepare", "--domain", "voice.example.org"])


def test_prepare_is_repeatable_and_never_starts_services(host):
    root, calls = host
    assert prepare() == 0
    path = root / "deploy/.env.production"
    original = path.read_bytes()
    assert prepare() == 0
    assert path.read_bytes() == original
    assert calls == []
    assert setup.configure.read_env(path)["CONTACT_DIALING_ENABLED"] == "false"


def test_conflicting_existing_configuration_is_preserved(host):
    root, calls = host
    assert prepare() == 0
    path = root / "deploy/.env.production"
    original = path.read_bytes()
    assert setup.main(["prepare", "--domain", "other.example.org"]) == 2
    assert path.read_bytes() == original
    assert not calls


@pytest.mark.parametrize(
    "arguments", [[], ["--approved"], ["--approved", "--release", "b" * 40]]
)
def test_install_requires_approval_and_matching_release(host, arguments):
    assert prepare() == 0
    assert setup.main(["install", *arguments]) == 2
    assert not any(call[0] == "bash" for call in host[1])


def test_install_uses_existing_backend_checks_without_publishing(host):
    assert prepare() == 0
    assert setup.main(["install", "--approved", "--release", SHA]) == 0
    assert host[1][-2:] == [
        ("bash", "scripts/deploy.sh"),
        ("bash", "scripts/healthcheck.sh", "--local-only"),
    ]


def test_existing_install_refuses_reinstallation(host):
    root, calls = host
    assert prepare() == 0
    (root / "deploy/.state").mkdir()
    (root / "deploy/.state/current").write_text("existing deployment")
    assert setup.main(["install", "--approved", "--release", SHA]) == 2
    assert not any(call[0] == "bash" for call in calls)


def test_check_reports_missing_tools_without_deploying(host, monkeypatch):
    assert prepare() == 0
    monkeypatch.setattr(setup.shutil, "which", lambda name: None)
    assert setup.main(["check"]) == 2
    assert host[1] == []


def test_failure_stops_before_healthcheck(host, monkeypatch):
    assert prepare() == 0
    original = setup.run

    def failing(*args, **kwargs):
        if args[0] == "bash":
            raise subprocess.CalledProcessError(1, args)
        return original(*args, **kwargs)

    monkeypatch.setattr(setup, "run", failing)
    assert setup.main(["install", "--approved", "--release", SHA]) == 2
    assert not any("scripts/healthcheck.sh" in call for call in host[1])


def test_dirty_release_refused(host, monkeypatch):
    assert prepare() == 0
    original = setup.run

    def dirty(*args, **kwargs):
        if args == ("git", "status", "--porcelain"):
            return subprocess.CompletedProcess(args, 0, " M app.py", "")
        return original(*args, **kwargs)

    monkeypatch.setattr(setup, "run", dirty)
    assert setup.main(["install", "--approved", "--release", SHA]) == 2
    assert not any(call[0] == "bash" for call in host[1])
