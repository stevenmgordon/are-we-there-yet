"""Optional Docker container isolation for executing untrusted candidate code and hidden graders."""

from __future__ import annotations

import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

from awty.proc import run_subprocess_bounded


@dataclass(frozen=True)
class DockerSandboxConfig:
    """Hardened container resource and security limits for sandboxed execution."""

    image: str
    memory_limit: str = "2g"
    cpus: str = "2"
    pids_limit: int = 256
    network: str = "none"
    read_only_root: bool = True


def check_docker_available(docker_bin: str = "docker") -> str:
    """Verify the Docker CLI is installed and return its resolved path."""
    resolved = shutil.which(docker_bin)
    if not resolved:
        raise RuntimeError(
            f"Docker CLI `{docker_bin}` not found on PATH. Install Docker or omit --docker-grader-image."
        )
    return resolved


def build_docker_run_command(
    config: DockerSandboxConfig,
    *,
    host_mount_dir: Path,
    container_workdir: str,
    inner_cmd: list[str],
    mount_read_only: bool = False,
    env_vars: dict[str, str] | None = None,
    container_name: str | None = None,
    docker_bin: str = "docker",
) -> list[str]:
    """Construct a hardened `docker run` invocation with dropped capabilities and no network."""
    mount_mode = "ro" if mount_read_only else "rw"
    cmd = [
        docker_bin,
        "run",
        "--rm",
    ]
    if container_name:
        cmd.extend(["--name", container_name])
    cmd.extend(
        [
            f"--network={config.network}",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--memory={config.memory_limit}",
            f"--cpus={config.cpus}",
            f"--pids-limit={config.pids_limit}",
        ]
    )
    if config.read_only_root:
        cmd.extend(["--read-only", "--tmpfs", "/tmp:rw,nosuid,size=256m"])

    if env_vars:
        for key, value in sorted(env_vars.items()):
            cmd.extend(["-e", f"{key}={value}"])

    cmd.extend(
        [
            "-v",
            f"{host_mount_dir.resolve()}:{container_workdir}:{mount_mode}",
            "-w",
            container_workdir,
            config.image,
            *inner_cmd,
        ]
    )
    return cmd


def run_in_docker_sandbox(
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
    """Execute `inner_cmd` inside a hardened Docker container with guaranteed container cleanup on timeout."""
    resolved = check_docker_available(docker_bin)
    container_name = f"awty-sandbox-{uuid.uuid4().hex[:12]}"
    cmd = build_docker_run_command(
        config,
        host_mount_dir=host_mount_dir,
        container_workdir=container_workdir,
        inner_cmd=inner_cmd,
        mount_read_only=mount_read_only,
        env_vars=env_vars,
        container_name=container_name,
        docker_bin=resolved,
    )
    try:
        return run_subprocess_bounded(cmd, cwd=host_mount_dir, timeout=timeout)
    except subprocess.TimeoutExpired:
        # Killing the docker CLI client does not stop the container; explicitly remove it.
        subprocess.run(
            [resolved, "rm", "-f", container_name],
            capture_output=True,
            check=False,
        )
        raise
