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
    import json

    calls: list[dict[str, object]] = []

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
        calls.append(
            {
                "image": config.image,
                "network": config.network,
                "workdir": container_workdir,
                "inner_cmd": inner_cmd,
                "env_vars": env_vars,
            }
        )
        # Emit valid pytest nonce sentinel (nonce is argv[5] in _harden_pytest_command).
        nonce = inner_cmd[5]
        payload = json.dumps({"passed": 1, "failed": 0, "errors": 0, "skipped": 0, "rc": 0})
        return subprocess.CompletedProcess(
            args=inner_cmd,
            returncode=0,
            stdout=f"1 passed\n__AWTY_PYTEST_RESULT__:{nonce}:{payload}\n",
            stderr="",
        )

    monkeypatch.setattr("awty.grader.run_in_docker_sandbox", fake_run_in_docker)

    task = load_task(TASK_01)
    with create_isolated_workspace(task.workspace_template_dir) as ws:
        res = grade_workspace(task, ws, docker_grader_image="awty-sandbox:latest")

    # Both visible smoke check AND hidden grader must execute inside Docker (never on host).
    assert len(calls) == 2
    assert res.passed is True
    assert res.visible_check_passed is True
    hidden_call = calls[-1]
    assert hidden_call["image"] == "awty-sandbox:latest"
    assert hidden_call["network"] == "none"
    assert hidden_call["workdir"] == "/grade"
    inner = hidden_call["inner_cmd"]
    assert isinstance(inner, list)
    assert inner[0] == "python3"
    assert inner[1] == "-I"
    assert "/grade" in inner


def test_run_in_docker_sandbox_removes_container_on_timeout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from awty.sandbox import run_in_docker_sandbox

    removed: list[list[str]] = []

    def fake_bounded(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=1.0)

    def fake_subproc_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        removed.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr("awty.sandbox.check_docker_available", lambda b="docker": "docker")
    monkeypatch.setattr("awty.sandbox.run_subprocess_bounded", fake_bounded)
    monkeypatch.setattr("awty.sandbox.subprocess.run", fake_subproc_run)

    with pytest.raises(subprocess.TimeoutExpired):
        run_in_docker_sandbox(
            DockerSandboxConfig(image="awty-sandbox:latest"),
            host_mount_dir=tmp_path,
            container_workdir="/grade",
            inner_cmd=["sleep", "60"],
            timeout=1.0,
        )

    assert len(removed) == 1
    assert removed[0][:3] == ["docker", "rm", "-f"]
    assert removed[0][3].startswith("awty-sandbox-")
