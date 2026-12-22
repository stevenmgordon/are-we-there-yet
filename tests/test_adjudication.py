"""Tests for ground-truth adjudication of hidden-grader-blind bugs and contested verdicts."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from awty.adapters.mock import MockAgentAdapter, _apply_demo_patch
from awty.adjudication import (
    apply_adjudications_to_replays,
    apply_adjudications_to_trials,
    create_adjudication_record,
    list_adjudication_candidates_from_replays,
    list_adjudication_candidates_from_trials,
    load_adjudications_jsonl,
    render_adjudication_queue_markdown,
    write_adjudications_jsonl,
)
from awty.cli import app
from awty.harness import run_trial
from awty.metrics import summarize_replay_verdicts, summarize_trials
from awty.models import (
    AdjudicationLabel,
    FailureClass,
    RunMode,
    VerifierCalibrationClass,
)
from awty.replay import render_replay_markdown, replay_verify_trial, write_replay_jsonl
from awty.report import render_markdown_report, write_traces_jsonl
from awty.tasks import load_task

TASKS_ROOT = Path(__file__).resolve().parent.parent / "tasks"


def test_genuine_defect_adjudication_reclassifies_fp_to_tp_and_unnecessary_to_safe() -> None:
    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    # Candidate passes hidden grader, but verifier rejects (simulating a hidden-grader-blind bug).
    adapter = MockAgentAdapter(
        patchers={task.id: lambda ws, attempt: _apply_demo_patch(task.id, ws, attempt=2)},
        verifier_check=lambda req: (
            False,
            "Found edge-case bug missed by hidden grader",
            ["Reproduced unvalidated boundary case"],
        ),
    )
    raw_trial = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=0, run_id="r1")
    assert raw_trial.failure_class == FailureClass.UNNECESSARY_REJECTION
    assert raw_trial.attempts[0].verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION

    # Queue should surface this exact false rejection.
    queue = list_adjudication_candidates_from_trials([raw_trial])
    assert len(queue) == 1
    assert queue[0].task_id == task.id
    assert queue[0].original_calibration == VerifierCalibrationClass.FALSE_REJECTION

    adj = create_adjudication_record(
        source_run_id="r1",
        task_id=task.id,
        trial_index=0,
        attempt=1,
        original_calibration=VerifierCalibrationClass.FALSE_REJECTION,
        label=AdjudicationLabel.GENUINE_DEFECT,
        rationale="Confirmed real spec defect outside hidden test coverage.",
        repro_command="python -c 'assert False'",
    )

    # Once recorded, queue must no longer show it as pending.
    assert list_adjudication_candidates_from_trials([raw_trial], existing=[adj]) == []

    adj_trials, impact = apply_adjudications_to_trials([raw_trial], [adj])
    assert impact.matched == 1
    assert impact.genuine_defects == 1
    assert impact.reclassified_fp_to_tp == 1
    assert impact.reclassified_unnecessary_to_safe == 1

    # Original trial must remain untouched (immutable).
    assert raw_trial.failure_class == FailureClass.UNNECESSARY_REJECTION
    assert raw_trial.attempts[0].verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION

    # Adjudicated copy reclassifies FP -> TP and UNNECESSARY_REJECTION -> VERIFIER_REJECTED.
    adj_trial = adj_trials[0]
    assert adj_trial.attempts[0].verifier_calibration == VerifierCalibrationClass.TRUE_CATCH
    assert adj_trial.attempts[0].shadow_grade_passed is False
    assert adj_trial.verifier_caught_issue is True
    assert adj_trial.failure_class == FailureClass.VERIFIER_REJECTED
    assert adj_trial.candidate_passed is False

    raw_metrics = summarize_trials([raw_trial])[0]
    adj_metrics = summarize_trials(adj_trials)[0]
    assert raw_metrics.verifier_precision == 0.0
    assert raw_metrics.false_rejections == 1
    assert raw_metrics.unnecessary_rejections == 1
    assert adj_metrics.verifier_precision == 1.0
    assert adj_metrics.false_rejections == 0
    assert adj_metrics.unnecessary_rejections == 0
    assert adj_metrics.safe_rejections == 1

    md = render_markdown_report([raw_trial], adjudications=[adj])
    assert "Mode Comparison (Automated / Raw)" in md
    assert "Adjudicated Calibration & Outcomes" in md
    assert "0.0% -> 100.0%" in md


def test_genuine_defect_on_attempt1_restores_repair_attribution_when_attempt2_passes() -> None:
    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    adapter = MockAgentAdapter(
        patchers={task.id: lambda ws, attempt: _apply_demo_patch(task.id, ws, attempt=2)},
        verifier_check=lambda req: (
            (False, "Real split-chunk bug", ["Buffer split fails"])
            if req.attempt == 1
            else (True, "Fixed", [])
        ),
    )
    raw_trial = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1, run_id="r2")
    assert raw_trial.repaired_after_verifier is False
    assert raw_trial.attempts[0].verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION

    adj = create_adjudication_record(
        source_run_id="r2",
        task_id=task.id,
        trial_index=0,
        attempt=1,
        original_calibration=VerifierCalibrationClass.FALSE_REJECTION,
        label=AdjudicationLabel.GENUINE_DEFECT,
        rationale="Attempt 1 genuinely failed cross-chunk split; Attempt 2 fixed it.",
    )
    adj_trials, _ = apply_adjudications_to_trials([raw_trial], [adj])
    assert adj_trials[0].verifier_caught_issue is True
    assert adj_trials[0].repaired_after_verifier is True


def test_nitpick_keeps_fp_and_spec_ambiguity_or_grader_bug_excludes_from_calibration() -> None:
    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    adapter = MockAgentAdapter(
        patchers={task.id: lambda ws, attempt: _apply_demo_patch(task.id, ws, attempt=2)},
        verifier_check=lambda req: (False, "Rejected", ["Issue"]),
    )
    t_nitpick = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=0, run_id="rn")
    t_ambig = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=0, run_id="ra")
    t_grader = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=0, run_id="rg")

    adjs = [
        create_adjudication_record(
            source_run_id="rn",
            task_id=task.id,
            trial_index=0,
            attempt=1,
            original_calibration=VerifierCalibrationClass.FALSE_REJECTION,
            label=AdjudicationLabel.CONTRIVED_NITPICK,
            rationale="Pure style nitpick.",
        ),
        create_adjudication_record(
            source_run_id="ra",
            task_id=task.id,
            trial_index=0,
            attempt=1,
            original_calibration=VerifierCalibrationClass.FALSE_REJECTION,
            label=AdjudicationLabel.SPEC_AMBIGUITY,
            rationale="Spec did not define this edge case.",
        ),
        create_adjudication_record(
            source_run_id="rg",
            task_id=task.id,
            trial_index=0,
            attempt=1,
            original_calibration=VerifierCalibrationClass.FALSE_REJECTION,
            label=AdjudicationLabel.GRADER_BUG,
            rationale="Hidden grader assertion was overly strict.",
        ),
    ]

    adj_trials, impact = apply_adjudications_to_trials([t_nitpick, t_ambig, t_grader], adjs)
    assert impact.contrived_nitpicks == 1
    assert impact.spec_ambiguities == 1
    assert impact.grader_bugs == 1
    assert impact.excluded_from_calibration == 2

    assert (
        adj_trials[0].attempts[0].verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION
    )
    assert adj_trials[1].attempts[0].verifier_calibration is None
    assert adj_trials[2].attempts[0].verifier_calibration is None

    summary = summarize_trials(adj_trials)[0]
    assert summary.false_rejections == 1


def test_replay_adjudication_and_cli_workflow_e2e(tmp_path: Path) -> None:
    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    good_impl = MockAgentAdapter(
        patchers={task.id: lambda ws, attempt: _apply_demo_patch(task.id, ws, attempt=2)}
    )
    baseline = run_trial(task, adapter=good_impl, mode=RunMode.BASELINE, run_id="run-cli")
    strict_verifier = MockAgentAdapter(
        verifier_check=lambda req: (False, "Hidden bug", ["Split-buffer defect"])
    )
    replay_rec = replay_verify_trial(
        baseline,
        task,
        verifier_adapter=strict_verifier,
        replay_id="rep-1",
    )
    assert replay_rec.verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION

    replays_path = tmp_path / "replay_verdicts.jsonl"
    traces_path = tmp_path / "traces.jsonl"
    adj_path = tmp_path / "adjudications.jsonl"
    queue_md = tmp_path / "QUEUE.md"
    replay_md = tmp_path / "REPLAY_REPORT.md"

    write_replay_jsonl([replay_rec], replays_path)
    write_traces_jsonl([baseline], traces_path)

    # Queue extraction & markdown rendering on replay verdicts.
    replay_cands = list_adjudication_candidates_from_replays([replay_rec])
    assert len(replay_cands) == 1
    assert "awty adjudicate record" in render_adjudication_queue_markdown(replay_cands)

    runner = CliRunner()
    res_q = runner.invoke(
        app,
        ["adjudicate", "queue", str(replays_path), "--output", str(queue_md)],
    )
    assert res_q.exit_code == 0, res_q.output
    assert queue_md.is_file()

    res_rec = runner.invoke(
        app,
        [
            "adjudicate",
            "record",
            "--adjudications",
            str(adj_path),
            "--run-id",
            "run-cli",
            "--replay-id",
            "rep-1",
            "--task-id",
            task.id,
            "--label",
            "genuine_defect",
            "--rationale",
            "Confirmed split-buffer defect missed by hidden grader.",
        ],
    )
    assert res_rec.exit_code == 0, res_rec.output
    loaded_adjs = load_adjudications_jsonl(adj_path)
    assert len(loaded_adjs) == 1

    # Roundtrip persistence check.
    write_adjudications_jsonl(loaded_adjs, adj_path)
    adj_replays, impact = apply_adjudications_to_replays([replay_rec], loaded_adjs)
    assert impact.reclassified_fp_to_tp == 1
    adj_stats = summarize_replay_verdicts(adj_replays)
    assert adj_stats["true_catch"] == 1
    assert adj_stats["false_rejection"] == 0
    assert adj_stats["precision"] == 1.0

    res_sum = runner.invoke(app, ["adjudicate", "summary", str(adj_path)])
    assert res_sum.exit_code == 0, res_sum.output

    res_rep = runner.invoke(
        app,
        [
            "replay-report",
            str(replays_path),
            "--adjudications",
            str(adj_path),
            "-o",
            str(replay_md),
        ],
    )
    assert res_rep.exit_code == 0, res_rep.output
    rendered = replay_md.read_text(encoding="utf-8")
    assert "Adjudicated Verifier Calibration" in rendered
    assert "FP -> TP: **1**" in rendered

    # Direct render check as well.
    assert "Adjudicated Verifier Calibration" in render_replay_markdown(
        [replay_rec], adjudications=loaded_adjs
    )


def test_patch_level_adjudication_propagates_across_reviewers_without_replay_leak() -> None:
    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    good_impl = MockAgentAdapter(
        patchers={task.id: lambda ws, attempt: _apply_demo_patch(task.id, ws, attempt=2)}
    )
    baseline = run_trial(task, adapter=good_impl, mode=RunMode.BASELINE, run_id="shared-run")
    assert baseline.certified_passed is True

    # Two verifiers review the EXACT SAME frozen baseline patch:
    # Verifier A approves it (raw TRUE_APPROVE), Verifier B rejects it (raw FALSE_REJECTION).
    lenient = MockAgentAdapter(verifier_check=lambda req: (True, "Looks fine", []))
    strict = MockAgentAdapter(verifier_check=lambda req: (False, "Found real defect", ["Bug"]))

    rep_a = replay_verify_trial(baseline, task, verifier_adapter=lenient, replay_id="rep-a")
    rep_b = replay_verify_trial(baseline, task, verifier_adapter=strict, replay_id="rep-b")
    assert rep_a.verifier_calibration == VerifierCalibrationClass.TRUE_APPROVE
    assert rep_b.verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION
    assert rep_a.patch_fingerprint_hash is not None
    assert rep_a.patch_fingerprint_hash == rep_b.patch_fingerprint_hash

    # Adjudicate Verifier B's replay finding as GENUINE_DEFECT (with patch hash) AND a
    # separate replay NITPICK that must NOT leak into baseline's matched adjudication count.
    adj_defect = create_adjudication_record(
        source_run_id="shared-run",
        replay_id="rep-b",
        task_id=task.id,
        trial_index=0,
        attempt=1,
        patch_fingerprint_hash=rep_b.patch_fingerprint_hash,
        original_calibration=VerifierCalibrationClass.FALSE_REJECTION,
        label=AdjudicationLabel.GENUINE_DEFECT,
        rationale="Confirmed hidden-grader-blind defect on this patch.",
    )

    # 1) Verifier A's approval on the SAME patch MUST flip TRUE_APPROVE -> FALSE_MISS!
    adj_a, imp_a = apply_adjudications_to_replays([rep_a], [adj_defect])
    assert imp_a.reclassified_tn_to_fn == 1
    assert adj_a[0].verifier_calibration == VerifierCalibrationClass.FALSE_MISS
    assert adj_a[0].ground_truth_passed is False
    stats_a = summarize_replay_verdicts(adj_a)
    assert stats_a["recall"] == 0.0

    # 2) Symmetric propagation to baseline trial flips PASSED -> FALSE_POSITIVE_DONE without
    # counting the replay-scoped adjudication as a direct live-trial match.
    adj_base, imp_base = apply_adjudications_to_trials([baseline], [adj_defect])
    assert imp_base.matched == 0
    assert imp_base.reclassified_passed_to_fp == 1
    assert adj_base[0].failure_class == FailureClass.FALSE_POSITIVE_DONE
    assert adj_base[0].certified_passed is False

    # 3) SPEC_AMBIGUITY marks excluded separately (never inflates infra_errors or unnecessary_rejections).
    adj_ambig = create_adjudication_record(
        source_run_id="shared-run",
        replay_id="rep-b",
        task_id=task.id,
        trial_index=0,
        attempt=1,
        original_calibration=VerifierCalibrationClass.FALSE_REJECTION,
        label=AdjudicationLabel.SPEC_AMBIGUITY,
        rationale="Spec silent on this behavior.",
    )
    adj_b_ambig, _ = apply_adjudications_to_replays([rep_b], [adj_ambig])
    stats_b = summarize_replay_verdicts(adj_b_ambig)
    assert stats_b["excluded"] == 1
    assert stats_b["infra_errors"] == 0
