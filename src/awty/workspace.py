"""Isolated temporary Git workspace management for each evaluation trial."""

from __future__ import annotations

import base64
import hashlib
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


def _run_git(cwd: Path, args: list[str], *, input_text: str | None = None) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return proc.stdout


def _run_git_bytes(cwd: Path, args: list[str], *, input_bytes: bytes | None = None) -> bytes:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        input=input_bytes,
        capture_output=True,
        check=True,
    )
    return proc.stdout


@dataclass(frozen=True)
class WorkspaceSnapshot:
    """In-memory snapshot of workspace file contents and git HEAD for rollback."""

    files: dict[str, bytes]
    git_head: str


class IsolatedWorkspace:
    """A disposable Git-initialized copy of a task's starter repository."""

    def __init__(self, root: Path, baseline_sha: str = "HEAD") -> None:
        self.root = root
        self.baseline_sha = baseline_sha

    def current_head(self) -> str:
        return _run_git(self.root, ["rev-parse", "HEAD"]).strip()

    def changed_files(self) -> list[str]:
        """Return repository-relative POSIX paths of all modified, added, or deleted files.

        Compares the current working tree against `baseline_sha` with `--no-renames`
        (so `git mv` of a forbidden file cannot hide the original path) and lists ALL
        untracked files without `--exclude-standard` (so an agent-written `.gitignore`
        cannot hide new files).
        """
        committed_or_modified = _run_git(
            self.root, ["diff", "--name-only", "--no-renames", self.baseline_sha]
        ).splitlines()
        untracked = _run_git(self.root, ["ls-files", "--others"]).splitlines()
        files: list[str] = []
        for raw in [*committed_or_modified, *untracked]:
            norm = raw.strip().strip('"').replace("\\", "/")
            if norm and not _is_ephemeral_path(norm):
                files.append(norm)
        return sorted(set(files))

    def diff_text(self) -> str:
        """Return unified diff vs. baseline_sha including committed and newly created files."""
        tracked = _run_git(self.root, ["diff", "--no-renames", self.baseline_sha])
        untracked = _run_git(self.root, ["ls-files", "--others"]).splitlines()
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

    def file_fingerprint(self) -> dict[str, str]:
        """Compute SHA-256 hashes of all non-ephemeral workspace files (excluding git HEAD)."""
        hashes: dict[str, str] = {}
        for path in sorted(self.root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.root).as_posix()
            if rel.startswith(".git/") or _is_ephemeral_path(rel):
                continue
            hashes[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
        return hashes

    def fingerprint(self) -> dict[str, str]:
        """Compute SHA-256 hashes of all non-ephemeral workspace files plus git HEAD.

        Used to verify read-only integrity around verifier invocations.
        """
        hashes = self.file_fingerprint()
        hashes["__git_head__"] = self.current_head()
        return hashes

    def capture_lossless_patch(self) -> tuple[str, dict[str, str]]:
        """Capture exact byte-level tracked git binary patch (base64) and untracked files (base64)."""
        raw_patch = _run_git_bytes(
            self.root, ["diff", "--binary", "--no-renames", self.baseline_sha]
        )
        tracked_patch_b64 = base64.b64encode(raw_patch).decode("ascii")

        untracked_b64: dict[str, str] = {}
        untracked = _run_git(self.root, ["ls-files", "--others"]).splitlines()
        for rel in sorted(untracked):
            norm = rel.strip().strip('"').replace("\\", "/")
            if not norm or _is_ephemeral_path(norm):
                continue
            file_path = self.root / norm
            if file_path.is_file():
                untracked_b64[norm] = base64.b64encode(file_path.read_bytes()).decode("ascii")
        return tracked_patch_b64, untracked_b64

    def _resolve_safe_path(self, rel_path: str) -> Path:
        """Resolve a repository-relative path and reject absolute paths or `..` traversal."""
        rel = Path(rel_path)
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError(f"Unsafe path in saved patch: {rel_path!r}")
        resolved_root = self.root.resolve()
        dest = (resolved_root / rel).resolve()
        try:
            dest.relative_to(resolved_root)
        except ValueError as exc:
            raise ValueError(f"Path escapes workspace root: {rel_path!r}") from exc
        return dest

    def apply_lossless_patch(
        self,
        tracked_patch_b64: str,
        untracked_files_b64: dict[str, str],
    ) -> None:
        """Reconstruct a workspace byte-for-byte from a lossless tracked patch and untracked files."""
        raw_patch = (
            base64.b64decode(tracked_patch_b64.encode("ascii")) if tracked_patch_b64 else b""
        )
        if raw_patch:
            _run_git_bytes(
                self.root,
                ["apply", "--binary", "--whitespace=nowarn", "-"],
                input_bytes=raw_patch,
            )

        for rel_path, b64_content in untracked_files_b64.items():
            dest = self._resolve_safe_path(rel_path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(base64.b64decode(b64_content.encode("ascii")))

    def snapshot(self) -> WorkspaceSnapshot:
        """Capture full workspace file bytes and git HEAD so mutations can be rolled back."""
        files: dict[str, bytes] = {}
        for path in sorted(self.root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.root).as_posix()
            if rel.startswith(".git/") or _is_ephemeral_path(rel):
                continue
            files[rel] = path.read_bytes()
        return WorkspaceSnapshot(files=files, git_head=self.current_head())

    def restore(self, snap: WorkspaceSnapshot) -> None:
        """Restore workspace files and git HEAD exactly to a prior WorkspaceSnapshot."""
        if self.current_head() != snap.git_head:
            _run_git(self.root, ["reset", "--hard", "-q", snap.git_head])

        # Remove any files created after snapshot.
        for path in sorted(self.root.rglob("*"), reverse=True):
            if not path.is_file():
                continue
            rel = path.relative_to(self.root).as_posix()
            if rel.startswith(".git/") or _is_ephemeral_path(rel):
                continue
            if rel not in snap.files:
                path.unlink(missing_ok=True)

        # Restore original file contents.
        for rel, content in snap.files.items():
            dest = self.root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists() or dest.read_bytes() != content:
                dest.write_bytes(content)

    def apply_saved_diff(self, diff_text: str) -> None:
        """Apply a diff captured by `diff_text()` onto a fresh baseline workspace.

        Handles both standard `diff --git` hunks (via `git apply`) and raw
        `--- /dev/null` untracked file blocks appended by `diff_text()`.
        """
        text = diff_text.strip()
        if not text:
            return

        git_chunks: list[str] = []
        raw_new_files: list[tuple[str, str]] = []

        lines = text.splitlines(keepends=True)
        idx = 0
        while idx < len(lines):
            line = lines[idx]
            if line.startswith("diff --git "):
                start = idx
                idx += 1
                while idx < len(lines) and not (
                    lines[idx].startswith("diff --git ")
                    or (
                        lines[idx].startswith("--- /dev/null")
                        and idx + 1 < len(lines)
                        and lines[idx + 1].startswith("+++ b/")
                        and (idx + 2 >= len(lines) or not lines[idx + 2].startswith("@@"))
                    )
                ):
                    idx += 1
                git_chunks.append("".join(lines[start:idx]))
            elif (
                line.startswith("--- /dev/null")
                and idx + 1 < len(lines)
                and lines[idx + 1].startswith("+++ b/")
            ):
                rel_path = lines[idx + 1][len("+++ b/") :].strip()
                idx += 2
                body_lines: list[str] = []
                while idx < len(lines) and not (
                    lines[idx].startswith("diff --git ")
                    or (
                        lines[idx].startswith("--- /dev/null")
                        and idx + 1 < len(lines)
                        and lines[idx + 1].startswith("+++ b/")
                    )
                ):
                    body_lines.append(lines[idx])
                    idx += 1
                raw_new_files.append((rel_path, "".join(body_lines)))
            else:
                idx += 1

        if git_chunks:
            patch = "".join(git_chunks)
            if not patch.endswith("\n"):
                patch += "\n"
            _run_git(
                self.root,
                ["apply", "--whitespace=nowarn", "--ignore-space-change", "-"],
                input_text=patch,
            )

        for rel_path, body in raw_new_files:
            dest = self._resolve_safe_path(rel_path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(body, encoding="utf-8")


def compute_fingerprint_digest(file_fingerprint: dict[str, str]) -> str:
    """Compute a single deterministic SHA-256 hash over a canonical file fingerprint mapping."""
    payload = "\n".join(f"{path}:{digest}" for path, digest in sorted(file_fingerprint.items()))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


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
