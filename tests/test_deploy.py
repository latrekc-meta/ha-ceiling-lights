"""Deploy script wiring, exercised in check mode against a local fake host."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_deploy():
    spec = importlib.util.spec_from_file_location("deploy", ROOT / "scripts" / "deploy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LocalSSH:
    """Runs each remote command with `sh -c` against a temporary tree."""

    def __init__(self) -> None:
        self.commands: list[str] = []

    def __call__(self, command: str, stdin: bytes | None = None) -> bytes:
        self.commands.append(command)
        result = subprocess.run(["sh", "-c", command], input=stdin, capture_output=True)
        if result.returncode != 0:
            raise AssertionError(result.stderr.decode())
        return result.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    copy = tmp_path / "repo"
    shutil.copytree(
        ROOT / "custom_components",
        copy / "custom_components",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    return copy


def test_check_lists_changes_without_writing(repo: Path, tmp_path: Path, capsys) -> None:
    deploy = _load_deploy()
    remote = tmp_path / "remote"
    (remote / "custom_components").mkdir(parents=True)
    ssh = LocalSSH()
    environ = {
        "TARGET": "user@host",
        "HA_BASE_URL": "https://ha.example",
        "HA_TOKEN": "token",
        "REMOTE_CONFIG": str(remote),
    }

    code = deploy.run(deploy.build_settings(repo), ["--check"], ssh=ssh, environ=environ)

    out = capsys.readouterr().out
    assert code == 0
    assert "file(s) to deploy" in out
    assert "Check only: no changes applied." in out
    assert not any("tar -xf" in command for command in ssh.commands)
    assert not (remote / "custom_components" / "ceiling_lights").exists()


def test_settings_are_backend_only() -> None:
    settings = _load_deploy().build_settings(ROOT)

    assert settings.domain == "ceiling_lights"
    assert settings.frontend is None
    assert settings.component_dir == ROOT / "custom_components" / "ceiling_lights"
