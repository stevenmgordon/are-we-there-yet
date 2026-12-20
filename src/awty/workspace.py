"""Isolated temporary Git workspace management for each evaluation trial."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def _run_git(cwd: Path, args: list[str]) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return proc.stdout


class IsolatedWorkspace:
    """A disposable Git-initialized copy of a task's starter repository."""

    def __init__(self, root: Path, baseline_sha: str = "HEAD") -> None:
        self.root = root
        self.baseline_sha = baseline_sha

    def changed_files(self) -> list[str]:
        """Return repository-relative POSIX paths of all modified, added, or deleted files.

        Compares the current working tree against `baseline_sha` so edits remain
        visible even if an agent commits inside the isolated workspace.
        """
        committed_or_modified = _run_git(
            self.root, ["diff", "--name-only", self.baseline_sha]
        ).splitlines()
        untracked = _run_git(self.root, ["ls-files", "--others", "--exclude-standard"]).splitlines()
        files: list[str] = []
        for raw in [*committed_or_modified, *untracked]:
            norm = raw.strip().strip('"').replace("\\", "/")
            if norm and not _is_ephemeral_path(norm):
                files.append(norm)
        return sorted(set(files))

    def diff_text(self) -> str:
        """Return unified diff vs. baseline_sha including committed and newly created files."""
        tracked = _run_git(self.root, ["diff", self.baseline_sha])
        untracked = _run_git(self.root, ["ls-files", "--others", "--exclude-standard"]).splitlines()
        extra_chunks: list[str] = []
        for rel in sorted(untracked):
            norm = rel.replace("\\", "/")
            if _is_ephemeral_path(norm):
                continue
            file_path = self.root / rel
            if file_path.is_file():
                try:
                    content = file_path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                extra_chunks.append(f"--- /dev/null\n+++ b/{norm}\n{content}\n")
        return (tracked + "\n" + "\n".join(extra_chunks)).strip()

    def diff_line_count(self) -> int:
        text = self.diff_text()
        if not text:
            return 0
        return len(text.splitlines())

    def fingerprint(self) -> dict[str, str]:
        """Compute deterministic SHA-256 hashes of all non-ephemeral workspace files.

        Used to enforce effect fencing around read-only verifier invocations.
        """
        hashes: dict[str, str] = {}
        for path in sorted(self.root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.root).as_posix()
            if rel.startswith(".git/") or _is_ephemeral_path(rel):
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            hashes[rel] = digest
        return hashes


def _is_ephemeral_path(posix_path: str) -> bool:
    parts = posix_path.split("/")
    ignored_dirs = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
    if any(part in ignored_dirs for part in parts):
        return True
    return posix_path.endswith(".pyc")


@contextmanager
def create_isolated_workspace(template_dir: Path) -> Iterator[IsolatedWorkspace]:
    """Copy a task template into a fresh temp directory and initialize baseline Git commit."""
    temp_root = Path(tempfile.mkdtemp(prefix="awty_ws_"))
    work_dir = temp_root / "repo"
    try:
        shutil.copytree(template_dir, work_dir)
        _run_git(work_dir, ["init", "-q"])
        _run_git(work_dir, ["config", "user.name", "are-we-there-yet"])
        _run_git(work_dir, ["config", "user.email", "awty@local"])
        _run_git(work_dir, ["config", "core.autocrlf", "false"])
        _run_git(work_dir, ["add", "."])
        _run_git(work_dir, ["commit", "-q", "-m", "initial task baseline"])
        baseline_sha = _run_git(work_dir, ["rev-parse", "HEAD"]).strip()
        yield IsolatedWorkspace(work_dir, baseline_sha=baseline_sha)
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)
