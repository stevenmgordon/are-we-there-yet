"""Unit tests for the optional hardened Docker sandbox runner and grader integration."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from awty.grader import grade_workspace
from awty.sandbox import DockerSandboxConfig, build_docker_run_command, check_docker_available
from awty.tasks import load_task
from awty.workspace import create_isolated_workspace

TASK_01 = Path(__file__).resolve().parent.parent / "tasks" / "01_idempotent_event_replay"


def test_build_docker_run_command_sets_hardened_flags(tmp_path: Path) -> None:
    cfg = DockerSandboxConfig(image="awty-sandbox:latest")
    cmd = build_docker_run_command(
        cfg,
        host_mount_dir=tmp_path,
        container_workdir="/grade",
        inner_cmd=["python3", "-I", "-m", "pytest"],
        mount_read_only=True,
        env_vars={"PYTHONSAFEPATH": "1"},
        docker_bin="docker",
    )
    assert cmd[:4] == ["docker", "run", "--rm", "--network=none"]
    assert "--cap-drop=ALL" in cmd
    assert "--security-opt=no-new-privileges" in cmd
    assert "--read-only" in cmd
    assert "--pids-limit=256" in cmd
    assert "-e" in cmd and "PYTHONSAFEPATH=1" in cmd
    assert f"{tmp_path.resolve()}:/grade:ro" in cmd
    assert cmd[-4:] == ["python3", "-I", "-m", "pytest"]


def test_check_docker_available_raises_clear_error_when_missing() -> None:
    with pytest.raises(RuntimeError, match="not found on PATH"):
        check_docker_available("definitely-not-a-real-docker-binary-awty")


def test_grade_workspace_routes_to_docker_sandbox_when_image_specified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_run_in_docker(
        config: DockerSandboxConfig,
        *,
        host_mount_dir: Path,
        container_workdir: str,
        inner_cmd: list[str],
        timeout: float,
        mount_read_only: bool = False,
        env_vars: dict[str, str] | None = None,
        docker_bin: str = "docker",
    ) -> subprocess.CompletedProcess[str]:
        captured["image"] = config.image
        captured["network"] = config.network
        captured["workdir"] = container_workdir
        captured["inner_cmd"] = inner_cmd
        captured["env_vars"] = env_vars
        assert (host_mount_dir / "__awty_hidden__" / "__awty_pytest.ini").is_file()
        return subprocess.CompletedProcess(
            args=inner_cmd, returncode=0, stdout="1 passed", stderr=""
        )

    monkeypatch.setattr("awty.grader.run_in_docker_sandbox", fake_run_in_docker)

    task = load_task(TASK_01)
    with create_isolated_workspace(task.workspace_template_dir) as ws:
        res = grade_workspace(task, ws, docker_grader_image="awty-sandbox:latest")

    assert res.passed is True
    assert captured["image"] == "awty-sandbox:latest"
    assert captured["network"] == "none"
    assert captured["workdir"] == "/grade"
    inner = captured["inner_cmd"]
    assert isinstance(inner, list)
    assert inner[0] == "python3"
    assert inner[1] == "-I"
    assert "/grade" in inner
