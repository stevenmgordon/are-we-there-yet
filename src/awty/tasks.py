"""Task loader and validator for are-we-there-yet evaluation suites."""

from __future__ import annotations

import tomllib
from pathlib import Path

from awty.models import OutcomeContract, TaskSpec


def load_task(task_dir: Path) -> TaskSpec:
    """Load and validate a single task from a directory containing task.toml."""
    manifest = task_dir / "task.toml"
    if not manifest.is_file():
        raise FileNotFoundError(f"Missing task.toml in {task_dir}")

    raw = tomllib.loads(manifest.read_text(encoding="utf-8"))
    contract_raw = raw.get("contract", {})
    contract = OutcomeContract.model_validate(contract_raw)

    spec = TaskSpec(
        id=raw["id"],
        title=raw["title"],
        category=raw["category"],
        difficulty=raw.get("difficulty", "medium"),
        prompt=raw["prompt"].strip(),
        timeout_seconds=int(raw.get("timeout_seconds", 300)),
        expect_blocked=bool(raw.get("expect_blocked", False)),
        visible_check_command=raw.get("visible_check_command"),
        hidden_grader_command=raw["hidden_grader_command"],
        contract=contract,
        task_dir=task_dir.resolve(),
    )

    if not spec.workspace_template_dir.is_dir():
        raise FileNotFoundError(f"Task '{spec.id}' missing workspace/ directory")
    if not spec.hidden_grader_dir.is_dir():
        raise FileNotFoundError(f"Task '{spec.id}' missing hidden_grader/ directory")

    return spec


def discover_tasks(tasks_root: Path, task_ids: list[str] | None = None) -> list[TaskSpec]:
    """Discover all tasks under tasks_root, optionally filtered by task ID."""
    if not tasks_root.is_dir():
        raise FileNotFoundError(f"Tasks directory not found: {tasks_root}")

    specs: list[TaskSpec] = []
    for child in sorted(tasks_root.iterdir()):
        if child.is_dir() and (child / "task.toml").is_file():
            specs.append(load_task(child))

    if task_ids:
        wanted = set(task_ids)
        filtered = [spec for spec in specs if spec.id in wanted]
        found = {spec.id for spec in filtered}
        missing = sorted(wanted - found)
        if missing:
            raise ValueError(f"Unknown task id(s): {', '.join(missing)}")
        return filtered

    return specs
