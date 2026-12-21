"""Process-tree-safe bounded subprocess execution for Windows and POSIX."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path


def _kill_process_tree(pid: int) -> None:
    """Terminate a subprocess and all of its descendants."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            capture_output=True,
            check=False,
        )
        return
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def run_subprocess_bounded(
    cmd: list[str],
    *,
    cwd: Path,
    timeout: float,
    input_text: str | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command with guaranteed timeout enforcement immune to Windows pipe deadlocks.

    Uses temporary files (instead of anonymous pipes) for stdin/stdout/stderr so that
    detached grandchild processes inheriting handles can never block Python's
    `_readerthread` or `proc.communicate()` past `timeout`.
    """
    with (
        tempfile.TemporaryFile(mode="w+b") as stdout_file,
        tempfile.TemporaryFile(mode="w+b") as stderr_file,
        tempfile.TemporaryFile(mode="w+b") as stdin_file,
    ):
        stdin_arg: object = subprocess.DEVNULL
        if input_text is not None:
            stdin_file.write(input_text.encode("utf-8"))
            stdin_file.flush()
            stdin_file.seek(0)
            stdin_arg = stdin_file

        popen_kwargs: dict[str, object] = {
            "cwd": cwd,
            "env": env,
            "stdin": stdin_arg,
            "stdout": stdout_file,
            "stderr": stderr_file,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            popen_kwargs["start_new_session"] = True

        proc = subprocess.Popen(cmd, **popen_kwargs)  # type: ignore[call-overload]
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _kill_process_tree(proc.pid)
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=5)
            stdout_file.seek(0)
            stderr_file.seek(0)
            out = stdout_file.read().decode("utf-8", errors="replace")
            err = stderr_file.read().decode("utf-8", errors="replace")
            raise subprocess.TimeoutExpired(
                cmd=cmd,
                timeout=timeout,
                output=out,
                stderr=err,
            ) from exc
        finally:
            # On POSIX, clean up any lingering background children left in the child's
            # dedicated process group even after the parent exited normally.
            if sys.platform != "win32":
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(proc.pid, signal.SIGKILL)

        stdout_file.seek(0)
        stderr_file.seek(0)
        out = stdout_file.read().decode("utf-8", errors="replace")
        err = stderr_file.read().decode("utf-8", errors="replace")
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=proc.returncode,
            stdout=out,
            stderr=err,
        )
