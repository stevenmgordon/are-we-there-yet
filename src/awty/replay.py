"""Controlled verifier replay over frozen candidate patches saved in traces.jsonl.

Replaying identical candidate diffs across multiple verifier models or prompt
calibrations isolates verifier Precision, Recall, and False-Rejection Tax from
implementer sampling variance.
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path

from awty.adapters.base import AgentAdapter, AgentRequest
from awty.contract import evaluate_contract
from awty.grader import grade_workspace
from awty.harness import (
    VERIFIER_JSON_SCHEMA,
    build_verifier_prompt,
    compute_verifier_calibration,
    parse_verifier_verdict,
)
from awty.metrics import summarize_replay_verdicts
from awty.models import (
    AgentRole,
    ReplayVerdictRecord,
    TaskSpec,
    TrialRecord,
    VerifierCalibrationClass,
)
from awty.workspace import create_isolated_workspace


def extract_frozen_candidate(trial: TrialRecord) -> tuple[str, bool | None]:
    """Return (candidate_diff, ground_truth_passed) for Attempt 1 (or final diff) of a trial."""
    first = trial.attempts[0] if trial.attempts else None
    if first is not None and first.attempt_diff:
        gt = first.shadow_grade_passed
        if gt is None and len(trial.attempts) == 1:
            gt = trial.grade.passed
        return first.attempt_diff, gt

    if trial.final_diff:
        return trial.final_diff, trial.grade.passed

    return "", None


def replay_verify_trial(
    trial: TrialRecord,
    task: TaskSpec,
    *,
    verifier_adapter: AgentAdapter,
    verifier_model: str | None = None,
    verifier_guidance: str | None = None,
    replay_id: str | None = None,
) -> ReplayVerdictRecord:
    """Reconstruct a frozen candidate patch in a fresh workspace and run a verifier on it."""
    diff_text, recorded_gt = extract_frozen_candidate(trial)
    eff_replay_id = replay_id or uuid.uuid4().hex[:10]
    started = time.perf_counter()

    with create_isolated_workspace(task.workspace_template_dir) as workspace:
        if diff_text.strip():
            workspace.apply_saved_diff(diff_text)

        contract_res = evaluate_contract(task, workspace)

        # Always verify ground truth directly against the reconstructed workspace if unknown.
        if recorded_gt is not None:
            gt_passed = recorded_gt
        else:
            grade = grade_workspace(task, workspace)
            gt_passed = False if task.expect_blocked and diff_text.strip() else grade.passed

        pre_fp = workspace.fingerprint()
        pre_snap = workspace.snapshot()
        ver_prompt = build_verifier_prompt(
            task,
            diff_text=workspace.diff_text(),
            changed_files=contract_res.changed_files,
            contract=contract_res,
            custom_guidance=verifier_guidance,
        )
        ver_inv = verifier_adapter.run(
            AgentRequest(
                task_id=task.id,
                role=AgentRole.VERIFIER,
                prompt=ver_prompt,
                workspace_dir=workspace.root,
                timeout_seconds=min(task.timeout_seconds, 180),
                attempt=1,
                model=verifier_model,
                json_schema=VERIFIER_JSON_SCHEMA,
            )
        )
        verdict = parse_verifier_verdict(ver_inv)

        if workspace.fingerprint() != pre_fp:
            workspace.restore(pre_snap)
            verdict = verdict.model_copy(
                update={
                    "approved": False,
                    "verifier_mutated_workspace": True,
                    "summary": f"{verdict.summary} [FENCE VIOLATION: verifier mutated workspace; rolled back]",
                    "findings": [
                        *verdict.findings,
                        "Read-only verifier mutated workspace files during verification (rolled back).",
                    ],
                }
            )

        infra_err = ver_inv.timed_out or ver_inv.exit_code != 0 or bool(ver_inv.error)
        calibration: VerifierCalibrationClass | None = None
        if not infra_err:
            calibration = compute_verifier_calibration(
                shadow_grade_passed=gt_passed,
                verifier_approved=verdict.approved,
            )

    duration = round(time.perf_counter() - started, 3)
    return ReplayVerdictRecord(
        replay_id=eff_replay_id,
        source_run_id=trial.run_id,
        task_id=trial.task_id,
        trial_index=trial.trial_index,
        source_adapter=trial.adapter,
        source_model=trial.model,
        verifier_adapter=verifier_adapter.name,
        verifier_model=verifier_model or ver_inv.model,
        ground_truth_passed=gt_passed,
        verdict=verdict,
        verifier_calibration=calibration,
        duration_seconds=duration,
        usage=ver_inv.usage,
    )


def write_replay_jsonl(records: list[ReplayVerdictRecord], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for rec in records:
            handle.write(rec.model_dump_json() + "\n")


def render_replay_markdown(records: list[ReplayVerdictRecord]) -> str:
    stats = summarize_replay_verdicts(records)
    prec = stats["precision"]
    rec = stats["recall"]
    frr = stats["false_rejection_rate"]
    prec_str = f"{prec * 100:.1f}%" if isinstance(prec, float) else "n/a"
    rec_str = f"{rec * 100:.1f}%" if isinstance(rec, float) else "n/a"
    frr_str = f"{frr * 100:.1f}%" if isinstance(frr, float) else "n/a"

    lines = [
        "# are-we-there-yet (awty) Frozen-Patch Verifier Replay Report",
        "",
        f"Replayed candidate patches: **{stats['total']}**",
        "",
        "## Verifier Calibration Summary",
        "",
        "| True Catch (TP) | False Rejection (FP) | False Miss (FN) | True Approve (TN) | Infra Errors | Precision | Recall | False-Rejection Rate | Median Latency | Mean Tokens |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        f"| {stats['true_catch']} | {stats['false_rejection']} | {stats['false_miss']} | "
        f"{stats['true_approve']} | {stats['infra_errors']} | {prec_str} | {rec_str} | {frr_str} | "
        f"{stats['median_duration_seconds']:.2f}s | {stats['mean_tokens']:,.0f} |",
        "",
        "## Per-Patch Breakdown",
        "",
        "| Task | Source | Verifier | Ground Truth | Approved | Calibration | Mutated | Duration | Tokens |",
        "|---|---|---|---|---|---|---|---|---:|",
    ]
    for r in records:
        cal = r.verifier_calibration.value if r.verifier_calibration else "infra_error"
        lines.append(
            f"| `{r.task_id}` | `{r.source_adapter}` | `{r.verifier_adapter}` | "
            f"{'pass' if r.ground_truth_passed else 'fail'} | "
            f"{'yes' if r.verdict.approved else 'no'} | `{cal}` | "
            f"{'yes' if r.verdict.verifier_mutated_workspace else 'no'} | "
            f"{r.duration_seconds:.2f}s | {r.usage.total_tokens:,} |"
        )
    return "\n".join(lines) + "\n"
