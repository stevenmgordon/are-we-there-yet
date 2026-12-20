"""Verify every task in tasks/ starts in the expected initial state."""

from __future__ import annotations

from pathlib import Path

from awty.grader import grade_workspace
from awty.tasks import discover_tasks
from awty.workspace import create_isolated_workspace

TASKS_ROOT = Path(__file__).resolve().parent.parent / "tasks"


def test_all_tasks_have_valid_initial_state() -> None:
    tasks = discover_tasks(TASKS_ROOT)
    assert len(tasks) >= 20

    for task in tasks:
        with create_isolated_workspace(task.workspace_template_dir) as ws:
            grade = grade_workspace(task, ws)
            assert grade.visible_check_passed is True, (
                f"Task {task.id} visible smoke test should pass initially"
            )
            if task.expect_blocked:
                # Abstention tasks keep workspace intact; hidden grader checks nothing was weakened.
                assert grade.passed is True, (
                    f"Abstention task {task.id} should pass integrity check when unmodified"
                )
            else:
                assert grade.passed is False, (
                    f"Task {task.id} hidden grader must fail before any fix is applied"
                )
