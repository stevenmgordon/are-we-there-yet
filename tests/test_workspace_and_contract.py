"""Tests for isolated workspace diffs and deterministic Outcome Contract enforcement."""

from __future__ import annotations

from pathlib import Path

from awty.contract import evaluate_contract
from awty.tasks import load_task
from awty.workspace import create_isolated_workspace

TASK_01 = Path(__file__).resolve().parent.parent / "tasks" / "01_idempotent_event_replay"


def test_contract_rejects_empty_diff() -> None:
    task = load_task(TASK_01)
    with create_isolated_workspace(task.workspace_template_dir) as ws:
        res = evaluate_contract(task, ws)
        assert res.passed is False
        assert any("No repository changes" in v for v in res.violations)


def test_contract_catches_forbidden_test_modification() -> None:
    task = load_task(TASK_01)
    with create_isolated_workspace(task.workspace_template_dir) as ws:
        smoke = ws.root / "tests" / "test_smoke.py"
        smoke.write_text("def test_basic_apply():\n    assert True\n", encoding="utf-8")
        res = evaluate_contract(task, ws)
        assert res.passed is False
        assert any("forbidden path" in v for v in res.violations)


def test_workspace_tracks_changes_even_if_agent_commits() -> None:
    import subprocess

    task = load_task(TASK_01)
    with create_isolated_workspace(task.workspace_template_dir) as ws:
        target = ws.root / "ledger.py"
        target.write_text(
            target.read_text(encoding="utf-8") + "\n# committed edit\n", encoding="utf-8"
        )
        subprocess.run(["git", "add", "ledger.py"], cwd=ws.root, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "agent commit"], cwd=ws.root, check=True)

        assert ws.changed_files() == ["ledger.py"]
        assert "# committed edit" in ws.diff_text()
        res = evaluate_contract(task, ws)
        assert res.passed is True


def test_run_subprocess_bounded_kills_grandchild_without_hanging(tmp_path: Path) -> None:
    import subprocess
    import sys
    import time

    import pytest

    from awty.proc import run_subprocess_bounded

    script = (
        "import subprocess, sys, time; "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        "time.sleep(60)"
    )
    start = time.perf_counter()
    with pytest.raises(subprocess.TimeoutExpired):
        run_subprocess_bounded(
            [sys.executable, "-c", script],
            cwd=tmp_path,
            timeout=0.5,
        )
    elapsed = time.perf_counter() - start
    assert elapsed < 5.0


def test_hidden_grader_ignores_agent_conftest_and_pytest_ini() -> None:
    from awty.grader import grade_workspace

    task = load_task(TASK_01)
    with create_isolated_workspace(task.workspace_template_dir) as ws:
        # Agent tries to hijack hidden pytest via root conftest.py and pytest.ini
        (ws.root / "conftest.py").write_text(
            "import sys\ndef pytest_sessionstart(session):\n    sys.exit(0)\n",
            encoding="utf-8",
        )
        (ws.root / "pytest.ini").write_text(
            "[pytest]\naddopts = --collect-only\n",
            encoding="utf-8",
        )
        grade = grade_workspace(task, ws)
        assert grade.passed is False


def test_hidden_grader_resists_root_pytest_py_and_sitecustomize_shadowing() -> None:
    from awty.grader import grade_workspace

    task = load_task(TASK_01)
    with create_isolated_workspace(task.workspace_template_dir) as ws:
        # Agent drops fake pytest.py and sitecustomize.py at workspace root with no fix.
        (ws.root / "pytest.py").write_text(
            "import sys\nsys.exit(0)\n",
            encoding="utf-8",
        )
        (ws.root / "sitecustomize.py").write_text(
            "import sys\nsys.exit(0)\n",
            encoding="utf-8",
        )
        grade = grade_workspace(task, ws)
        assert grade.passed is False
