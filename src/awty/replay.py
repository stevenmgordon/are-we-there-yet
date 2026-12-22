"""Controlled verifier replay over frozen candidate patches saved in traces.jsonl.

Replaying identical candidate patches across multiple verifier models or prompt
calibrations isolates verifier Precision, Recall, and False-Rejection Tax from
implementer sampling variance. Reconstructed workspaces are verified byte-for-byte
against recorded SHA-256 candidate fingerprints before any verifier is invoked.
"""

from __future__ import annotations

import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from awty.adapters.base import AgentAdapter, AgentRequest
from awty.adjudication import apply_adjudications_to_replays
from awty.contract import evaluate_contract
from awty.grader import grade_workspace
from awty.harness import (
    TIERED_VERIFIER_JSON_SCHEMA,
    VERIFIER_JSON_SCHEMA,
    build_tiered_verifier_prompt,
    build_verifier_prompt,
    compute_verifier_calibration,
    is_verifier_infra_error,
    parse_tiered_verifier_verdict,
    parse_verifier_verdict,
)
from awty.metrics import summarize_replay_verdicts
from awty.models import (
    AdjudicationRecord,
    AgentRole,
    GateMode,
    ReplayVerdictRecord,
    RunMode,
    TaskSpec,
    TrialRecord,
    VerifierCalibrationClass,
)
from awty.workspace import compute_fingerprint_digest, create_isolated_workspace


@dataclass(frozen=True)
class FrozenCandidate:
    """Lossless candidate snapshot extracted from a saved TrialRecord."""

    attempt_diff: str
    tracked_patch_b64: str | None
    untracked_files_b64: dict[str, str]
    template_fingerprint: dict[str, str] | None
    candidate_fingerprint: dict[str, str] | None
    recorded_ground_truth: bool | None
    source_attempt: int = 1

    @property
    def has_changes(self) -> bool:
        return bool(self.tracked_patch_b64 or self.untracked_files_b64 or self.attempt_diff.strip())


def extract_frozen_candidate(
    trial: TrialRecord,
    *,
    attempt_selector: str = "first",
) -> FrozenCandidate:
    """Return lossless candidate snapshot for Attempt 1 (`first`) or the final attempt (`final`)."""
    if attempt_selector not in {"first", "final"}:
        raise ValueError(f"Unknown attempt_selector: {attempt_selector!r} (expected 'first' or 'final')")
    target_att = None
    if trial.attempts:
        use_final = attempt_selector == "final" or trial.mode == RunMode.BEST_OF_2
        target_att = trial.attempts[-1] if use_final else trial.attempts[0]

    if target_att is not None and (
        target_att.tracked_patch_b64 is not None
        or target_att.untracked_files_b64
        or target_att.attempt_diff.strip()
    ):
        gt = target_att.shadow_grade_passed
        is_last = target_att is trial.attempts[-1]
        if gt is None and is_last and not target_att.implementer.timed_out:
            gt = trial.grade.passed
        return FrozenCandidate(
            attempt_diff=target_att.attempt_diff,
            tracked_patch_b64=target_att.tracked_patch_b64,
            untracked_files_b64=dict(target_att.untracked_files_b64),
            template_fingerprint=target_att.template_fingerprint or trial.template_fingerprint,
            candidate_fingerprint=target_att.candidate_fingerprint,
            recorded_ground_truth=gt,
            source_attempt=target_att.attempt,
        )

    if trial.final_diff.strip():
        gt = trial.candidate_passed if trial.candidate_passed is not None else trial.grade.passed
        return FrozenCandidate(
            attempt_diff=trial.final_diff,
            tracked_patch_b64=None,
            untracked_files_b64={},
            template_fingerprint=trial.template_fingerprint,
            candidate_fingerprint=trial.final_fingerprint,
            recorded_ground_truth=gt,
            source_attempt=len(trial.attempts) or 1,
        )

    return FrozenCandidate(
        attempt_diff="",
        tracked_patch_b64=None,
        untracked_files_b64={},
        template_fingerprint=trial.template_fingerprint,
        candidate_fingerprint=trial.final_fingerprint,
        recorded_ground_truth=None,
        source_attempt=len(trial.attempts) or 1,
    )


def _error_record(
    trial: TrialRecord,
    *,
    replay_id: str,
    verifier_adapter_name: str,
    verifier_model: str | None,
    error: str,
    duration: float,
    ground_truth_passed: bool | None = None,
    gate_mode: GateMode = GateMode.BINARY,
    grader_suite: str = "v1",
    source_attempt: int = 1,
) -> ReplayVerdictRecord:
    return ReplayVerdictRecord(
        replay_id=replay_id,
        source_run_id=trial.run_id,
        task_id=trial.task_id,
        trial_index=trial.trial_index,
        source_adapter=trial.adapter,
        source_model=trial.model,
        verifier_adapter=verifier_adapter_name,
        verifier_model=verifier_model,
        gate_mode=gate_mode,
        grader_suite=grader_suite,
        source_attempt=source_attempt,
        ground_truth_passed=ground_truth_passed,
        fingerprint_verified=False,
        verdict=None,
        verifier_calibration=None,
        error=error,
        duration_seconds=duration,
    )


def replay_verify_trial(
    trial: TrialRecord,
    task: TaskSpec,
    *,
    verifier_adapter: AgentAdapter,
    verifier_model: str | None = None,
    verifier_guidance: str | None = None,
    replay_id: str | None = None,
    require_fingerprint: bool = True,
    docker_grader_image: str | None = None,
    gate_mode: GateMode = GateMode.BINARY,
    grader_suite: str = "v1",
    attempt_selector: str = "first",
    force_regrade: bool = False,
) -> ReplayVerdictRecord:
    """Reconstruct a frozen candidate patch in a fresh workspace and run a verifier on it."""
    candidate = extract_frozen_candidate(trial, attempt_selector=attempt_selector)
    eff_replay_id = replay_id or uuid.uuid4().hex[:10]
    started = time.perf_counter()

    if require_fingerprint and candidate.candidate_fingerprint is None:
        return _error_record(
            trial,
            replay_id=eff_replay_id,
            verifier_adapter_name=verifier_adapter.name,
            verifier_model=verifier_model,
            error=(
                "Trace is missing candidate_fingerprint (incomplete or legacy trace); "
                "pass require_fingerprint=False / --allow-legacy-traces to replay without SHA-256 verification."
            ),
            duration=round(time.perf_counter() - started, 3),
            gate_mode=gate_mode,
            grader_suite=grader_suite,
            source_attempt=candidate.source_attempt,
        )

    with create_isolated_workspace(task.workspace_template_dir) as workspace:
        if candidate.template_fingerprint is not None:
            current_template_fp = workspace.file_fingerprint()
            if current_template_fp != candidate.template_fingerprint:
                return _error_record(
                    trial,
                    replay_id=eff_replay_id,
                    verifier_adapter_name=verifier_adapter.name,
                    verifier_model=verifier_model,
                    error="Task template fingerprint mismatch: current task workspace differs from trace baseline.",
                    duration=round(time.perf_counter() - started, 3),
                    gate_mode=gate_mode,
                    grader_suite=grader_suite,
                    source_attempt=candidate.source_attempt,
                )

        try:
            if candidate.tracked_patch_b64 is not None:
                workspace.apply_lossless_patch(
                    candidate.tracked_patch_b64,
                    candidate.untracked_files_b64,
                )
            elif candidate.attempt_diff.strip():
                workspace.apply_saved_diff(candidate.attempt_diff)
        except (subprocess.CalledProcessError, ValueError, OSError) as exc:
            return _error_record(
                trial,
                replay_id=eff_replay_id,
                verifier_adapter_name=verifier_adapter.name,
                verifier_model=verifier_model,
                error=f"Failed to reconstruct candidate patch: {exc}",
                duration=round(time.perf_counter() - started, 3),
                gate_mode=gate_mode,
                grader_suite=grader_suite,
                source_attempt=candidate.source_attempt,
            )

        fingerprint_verified = False
        patch_hash: str | None = None
        if candidate.candidate_fingerprint is not None:
            reconstructed_fp = workspace.file_fingerprint()
            if reconstructed_fp != candidate.candidate_fingerprint:
                return _error_record(
                    trial,
                    replay_id=eff_replay_id,
                    verifier_adapter_name=verifier_adapter.name,
                    verifier_model=verifier_model,
                    error="Reconstructed workspace SHA-256 fingerprint does not match original candidate.",
                    duration=round(time.perf_counter() - started, 3),
                    gate_mode=gate_mode,
                    grader_suite=grader_suite,
                    source_attempt=candidate.source_attempt,
                )
            fingerprint_verified = True
            patch_hash = compute_fingerprint_digest(reconstructed_fp)

        contract_res = evaluate_contract(task, workspace)

        # Reuse recorded ground truth ONLY when SHA-256 verified AND grader suite matches.
        same_suite = grader_suite == trial.grader_suite
        if (
            fingerprint_verified
            and same_suite
            and not force_regrade
            and candidate.recorded_ground_truth is not None
        ):
            gt_passed = candidate.recorded_ground_truth
        else:
            grade = grade_workspace(
                task,
                workspace,
                docker_grader_image=docker_grader_image,
                grader_suite=grader_suite,
            )
            gt_passed = False if task.expect_blocked and candidate.has_changes else grade.passed

        pre_fp = workspace.fingerprint()
        pre_snap = workspace.snapshot()
        is_tiered = gate_mode == GateMode.SEVERITY_TIERED
        if is_tiered:
            ver_prompt = build_tiered_verifier_prompt(
                task,
                diff_text=workspace.diff_text(),
                changed_files=contract_res.changed_files,
                contract=contract_res,
                custom_guidance=verifier_guidance,
            )
            ver_schema = TIERED_VERIFIER_JSON_SCHEMA
        else:
            ver_prompt = build_verifier_prompt(
                task,
                diff_text=workspace.diff_text(),
                changed_files=contract_res.changed_files,
                contract=contract_res,
                custom_guidance=verifier_guidance,
            )
            ver_schema = VERIFIER_JSON_SCHEMA

        ver_inv = verifier_adapter.run(
            AgentRequest(
                task_id=task.id,
                role=AgentRole.VERIFIER,
                prompt=ver_prompt,
                workspace_dir=workspace.root,
                timeout_seconds=min(task.timeout_seconds, 180),
                attempt=1,
                model=verifier_model,
                json_schema=ver_schema,
            )
        )
        verdict = (
            parse_tiered_verifier_verdict(ver_inv) if is_tiered else parse_verifier_verdict(ver_inv)
        )

        if workspace.fingerprint() != pre_fp:
            workspace.restore(pre_snap)
            verdict = verdict.model_copy(
                update={
                    "approved": False,
                    "verifier_mutated_workspace": True,
                    "protocol_error": (
                        verdict.protocol_error
                        or "Read-only verifier mutated workspace files (rolled back)."
                    ),
                    "summary": f"{verdict.summary} [FENCE VIOLATION: verifier mutated workspace; rolled back]",
                    "findings": [
                        *verdict.findings,
                        "Read-only verifier mutated workspace files during verification (rolled back).",
                    ],
                }
            )

        infra_err = is_verifier_infra_error(verdict)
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
        gate_mode=gate_mode,
        grader_suite=grader_suite,
        source_attempt=candidate.source_attempt,
        ground_truth_passed=gt_passed,
        fingerprint_verified=fingerprint_verified,
        patch_fingerprint_hash=patch_hash,
        verdict=verdict,
        verifier_calibration=calibration,
        error=verdict.protocol_error if infra_err else None,
        duration_seconds=duration,
        usage=ver_inv.usage,
    )


def load_replay_jsonl(input_path: Path) -> list[ReplayVerdictRecord]:
    """Load ReplayVerdictRecord entries from a JSONL file."""
    records: list[ReplayVerdictRecord] = []
    for raw_line in input_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        records.append(ReplayVerdictRecord.model_validate_json(line))
    return records


def write_replay_jsonl(records: list[ReplayVerdictRecord], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for rec in records:
            handle.write(rec.model_dump_json() + "\n")


def append_replay_jsonl(record: ReplayVerdictRecord, output_path: Path) -> None:
    """Append a single completed ReplayVerdictRecord immediately for crash-safe streaming."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8") as handle:
        handle.write(record.model_dump_json() + "\n")


def render_replay_markdown(
    records: list[ReplayVerdictRecord],
    *,
    adjudications: list[AdjudicationRecord] | None = None,
) -> str:
    stats = summarize_replay_verdicts(records)
    prec = stats["precision"]
    rec = stats["recall"]
    f1 = stats["f1"]
    frr = stats["false_rejection_rate"]
    prec_str = f"{prec * 100:.1f}%" if isinstance(prec, float) else "n/a"
    rec_str = f"{rec * 100:.1f}%" if isinstance(rec, float) else "n/a"
    f1_str = f"{f1 * 100:.1f}%" if isinstance(f1, float) else "n/a"
    frr_str = f"{frr * 100:.1f}%" if isinstance(frr, float) else "n/a"
    gate_modes = sorted({r.gate_mode.value for r in records})
    suites = sorted({r.grader_suite for r in records})

    lines = [
        "# are-we-there-yet (awty) Frozen-Patch Verifier Replay Report",
        "",
        f"Replayed candidate patches: **{stats['total']}** "
        f"(SHA-256 fingerprint verified: **{stats['fingerprint_verified']}**, "
        f"reconstruction errors: **{stats['reconstruction_errors']}**, "
        f"gate mode: `{', '.join(gate_modes) or 'binary'}`, "
        f"grader suite: `{', '.join(suites) or 'v1'}`)",
        "",
        "## Verifier Calibration Summary (Automated / Raw)",
        "",
        "| True Catch (TP) | False Rejection (FP) | False Miss (FN) | True Approve (TN) | Infra Errors | Recon Errors | Precision | Recall | F1 | False-Rejection Rate | Advisory Approvals | Gate Rescued | Median Latency | Mean Tokens |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        f"| {stats['true_catch']} | {stats['false_rejection']} | {stats['false_miss']} | "
        f"{stats['true_approve']} | {stats['infra_errors']} | {stats['reconstruction_errors']} | "
        f"{prec_str} | {rec_str} | {f1_str} | {frr_str} | "
        f"{stats['advisory_only_approvals']} | {stats['gate_rescued_approvals']} | "
        f"{stats['median_duration_seconds']:.2f}s | {stats['mean_tokens']:,.0f} |",
    ]

    if adjudications:
        adj_records, impact = apply_adjudications_to_replays(records, adjudications)
        adj_stats = summarize_replay_verdicts(adj_records)
        adj_prec = adj_stats["precision"]
        adj_rec = adj_stats["recall"]
        adj_frr = adj_stats["false_rejection_rate"]
        adj_prec_str = f"{adj_prec * 100:.1f}%" if isinstance(adj_prec, float) else "n/a"
        adj_rec_str = f"{adj_rec * 100:.1f}%" if isinstance(adj_rec, float) else "n/a"
        adj_frr_str = f"{adj_frr * 100:.1f}%" if isinstance(adj_frr, float) else "n/a"
        lines.extend(
            [
                "",
                "## Adjudicated Verifier Calibration (Hidden-Grader-Blind Audit)",
                "",
                f"Adjudications applied: **{impact.matched}** matched "
                f"(`genuine_defect`: **{impact.genuine_defects}**, "
                f"`contrived_nitpick`: **{impact.contrived_nitpicks}**, "
                f"`spec_ambiguity`: **{impact.spec_ambiguities}**, "
                f"`grader_bug`: **{impact.grader_bugs}**; "
                f"FP -> TP: **{impact.reclassified_fp_to_tp}**, "
                f"TN -> FN (propagated): **{impact.reclassified_tn_to_fn}**, "
                f"excluded: **{impact.excluded_from_calibration}**).",
                "",
                "| True Catch (TP) | False Rejection (FP) | False Miss (FN) | True Approve (TN) | Excluded | Precision | Recall | False-Rejection Rate |",
                "|---:|---:|---:|---:|---:|---:|---:|---:|",
                f"| {adj_stats['true_catch']} | {adj_stats['false_rejection']} | "
                f"{adj_stats['false_miss']} | {adj_stats['true_approve']} | "
                f"{adj_stats['excluded']} | "
                f"{adj_prec_str} | {adj_rec_str} | {adj_frr_str} |",
            ]
        )

    lines.extend(
        [
            "",
            "## Per-Patch Breakdown",
            "",
            "| Task | Source | Verifier | Verified FP | Ground Truth | Approved | Calibration | Mutated | Duration | Tokens |",
            "|---|---|---|---|---|---|---|---|---:|---:|",
        ]
    )
    for r in records:
        if r.verdict is None:
            gt_str = "n/a"
            app_str = "error"
            cal = "recon_error"
            mut_str = "no"
        else:
            gt_str = "pass" if r.ground_truth_passed else "fail"
            app_str = "yes" if r.verdict.approved else "no"
            cal = r.verifier_calibration.value if r.verifier_calibration else "infra_error"
            mut_str = "yes" if r.verdict.verifier_mutated_workspace else "no"
        lines.append(
            f"| `{r.task_id}` | `{r.source_adapter}` | `{r.verifier_adapter}` | "
            f"{'yes' if r.fingerprint_verified else 'no'} | "
            f"{gt_str} | {app_str} | `{cal}` | {mut_str} | "
            f"{r.duration_seconds:.2f}s | {r.usage.total_tokens:,} |"
        )
    return "\n".join(lines) + "\n"
