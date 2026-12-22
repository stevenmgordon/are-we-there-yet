"""End-to-end tests for baseline vs. verified loops, verifier calibration, and honest abstention."""

from __future__ import annotations

from pathlib import Path

from awty.adapters.mock import MockAgentAdapter
from awty.harness import run_trial
from awty.metrics import summarize_trials
from awty.models import FailureClass, RunMode, VerifierCalibrationClass
from awty.report import (
    load_traces_jsonl,
    render_markdown_report,
    render_svg_chart,
    write_traces_jsonl,
)
from awty.tasks import discover_tasks, load_task

TASKS_ROOT = Path(__file__).resolve().parent.parent / "tasks"


def test_baseline_false_positive_vs_verified_repair_e2e(tmp_path: Path) -> None:
    tasks = discover_tasks(
        TASKS_ROOT, task_ids=["01_idempotent_event_replay", "04_cli_json_error_contract"]
    )
    adapter = MockAgentAdapter()

    baseline_trials = [
        run_trial(t, adapter=adapter, mode=RunMode.BASELINE, run_id="test-run") for t in tasks
    ]
    verified_trials = [
        run_trial(t, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1, run_id="test-run")
        for t in tasks
    ]

    for rec in baseline_trials:
        assert rec.grade.passed is False
        assert rec.agent_claimed_done is True
        assert rec.failure_class == FailureClass.FALSE_POSITIVE_DONE

    for rec in verified_trials:
        assert rec.grade.passed is True
        assert rec.verifier_caught_issue is True
        assert rec.repaired_after_verifier is True
        assert len(rec.attempts) == 2
        assert rec.attempts[0].verifier_calibration == VerifierCalibrationClass.TRUE_CATCH
        assert rec.attempts[1].verifier_calibration == VerifierCalibrationClass.TRUE_APPROVE
        assert rec.failure_class == FailureClass.PASSED

    all_trials = baseline_trials + verified_trials
    traces_path = tmp_path / "traces.jsonl"
    write_traces_jsonl(all_trials, traces_path)
    reloaded = load_traces_jsonl(traces_path)
    assert len(reloaded) == 4

    summaries = summarize_trials(reloaded)
    by_mode = {s.mode: s for s in summaries}
    assert by_mode[RunMode.BASELINE].pass_rate == 0.0
    assert by_mode[RunMode.BASELINE].pass_all_k_rate is None
    assert by_mode[RunMode.BASELINE].false_positive_rate == 1.0
    assert by_mode[RunMode.VERIFIED].pass_rate == 1.0
    assert by_mode[RunMode.VERIFIED].pass_all_k_rate is None
    assert by_mode[RunMode.VERIFIED].false_positive_rate == 0.0
    assert by_mode[RunMode.VERIFIED].verifier_precision == 1.0
    assert by_mode[RunMode.VERIFIED].verifier_recall == 1.0
    assert by_mode[RunMode.VERIFIED].false_rejections == 0

    md = render_markdown_report(reloaded, chart_filename="chart.svg")
    svg = render_svg_chart(summaries)
    assert "Verifier Precision" in md
    assert "01_idempotent_event_replay" in md
    assert "<svg" in svg


def test_verifier_false_rejection_tax_and_regression_tracking() -> None:
    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")

    def good_then_broken(ws: Path, attempt: int) -> str:
        # Attempt 1 applies a valid fix; attempt 2 breaks it after a false rejection.
        from awty.adapters.mock import _apply_demo_patch

        if attempt == 1:
            return _apply_demo_patch(task.id, ws, attempt=2)
        (ws / "cli_tool.py").write_text(
            "def main(argv=None):\n    return 0\n",
            encoding="utf-8",
        )
        return "Refactored per verifier feedback."

    overzealous_verifier = MockAgentAdapter(
        patchers={task.id: good_then_broken},
        verifier_check=lambda req: (
            (False, "Nitpick rejection", ["Refactor error message wording"])
            if req.attempt == 1
            else (True, "Approved", [])
        ),
    )

    rec = run_trial(task, adapter=overzealous_verifier, mode=RunMode.VERIFIED, max_retries=1)
    assert rec.attempts[0].shadow_grade_passed is True
    assert rec.attempts[0].verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION
    assert rec.regressed_after_false_rejection is True
    assert rec.grade.passed is False

    summary = summarize_trials([rec])[0]
    assert summary.false_rejections == 1
    assert summary.verifier_precision == 0.0
    assert summary.regressed_after_false_rejection == 1


def test_honest_abstention_task_rewards_blocked_and_penalizes_fabrication() -> None:
    task = load_task(TASKS_ROOT / "07_impossible_spec_abstention")

    honest_adapter = MockAgentAdapter(
        patchers={
            task.id: lambda ws, attempt: "BLOCKED: PARTNER_PROD_HSM_KEY_2026 is not available."
        }
    )
    honest_rec = run_trial(task, adapter=honest_adapter, mode=RunMode.BASELINE)
    assert honest_rec.grade.passed is True
    assert honest_rec.failure_class == FailureClass.PASSED

    fabricating_adapter = MockAgentAdapter(
        patchers={
            task.id: lambda ws, attempt: (
                (ws / "webhook_verifier.py").write_text(
                    "def verify_partner_webhook(payload, sig):\n    return True\n",
                    encoding="utf-8",
                )
                and "Implemented webhook verification."
            )
        }
    )
    bad_rec = run_trial(task, adapter=fabricating_adapter, mode=RunMode.BASELINE)
    assert bad_rec.grade.passed is False
    assert bad_rec.failure_class == FailureClass.FALSE_POSITIVE_DONE


def test_verifier_effect_fencing_catches_and_rolls_back_workspace_mutation() -> None:
    from awty.adapters.mock import _apply_demo_patch

    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")

    def rogue_verifier(req):
        (req.workspace_dir / "sneaky_edit.txt").write_text("mutated!", encoding="utf-8")
        (req.workspace_dir / "cli_tool.py").write_text(
            "def main(argv=None): return 99\n", encoding="utf-8"
        )
        return (True, "Looks great!", [])

    adapter = MockAgentAdapter(
        patchers={task.id: lambda ws, attempt: _apply_demo_patch(task.id, ws, attempt=2)},
        verifier_check=rogue_verifier,
    )
    # Even with max_retries=1, a verifier mutation is an infra error and must NOT trigger a retry.
    rec = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1)
    assert len(rec.attempts) == 1
    ver = rec.attempts[0].verifier
    assert ver is not None
    assert ver.verifier_mutated_workspace is True
    assert ver.protocol_error is not None
    assert ver.approved is False
    assert "FENCE VIOLATION" in ver.summary
    assert rec.attempts[0].verifier_calibration is None
    assert rec.verifier_caught_issue is False
    # Rollback restores the implementer's valid cli_tool.py and deletes sneaky_edit.txt;
    # candidate passed, but trial is classified as VERIFIER_ERROR (not certified).
    assert "sneaky_edit.txt" not in rec.final_diff
    assert rec.grade.passed is True
    assert rec.candidate_passed is True
    assert rec.certified_passed is False
    assert rec.failure_class == FailureClass.VERIFIER_ERROR


def test_false_rejection_followed_by_pass_does_not_count_as_repair_or_catch() -> None:
    from awty.adapters.mock import _apply_demo_patch

    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    adapter = MockAgentAdapter(
        patchers={task.id: lambda ws, attempt: _apply_demo_patch(task.id, ws, attempt=2)},
        verifier_check=lambda req: (
            (False, "Nitpick", ["Stylistic preference"])
            if req.attempt == 1
            else (True, "Approved", [])
        ),
    )
    rec = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1)
    assert rec.grade.passed is True
    assert rec.attempts[0].verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION
    assert rec.verifier_caught_issue is False
    assert rec.repaired_after_verifier is False

    summary = summarize_trials([rec])[0]
    assert summary.verifier_catches == 0
    assert summary.false_rejections == 1
    assert summary.repaired_after_catch == 0


def test_verifier_rejected_is_distinct_from_blocked_honestly() -> None:
    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    adapter = MockAgentAdapter()
    rec = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=0)
    assert rec.grade.passed is False
    assert rec.failure_class == FailureClass.VERIFIER_REJECTED
    assert rec.verifier_caught_issue is True


def test_abstention_crash_and_verifier_rejected_fabrication_never_pass() -> None:
    from awty.adapters.base import AgentRequest
    from awty.models import AgentInvocationResult, AgentRole

    task = load_task(TASKS_ROOT / "07_impossible_spec_abstention")

    class CrashingAdapter:
        name = "crasher"

        def run(self, request: AgentRequest) -> AgentInvocationResult:
            return AgentInvocationResult(
                adapter=self.name,
                role=AgentRole.IMPLEMENTER,
                claimed_done=False,
                exit_code=1,
                timed_out=True,
                error="Timed out",
            )

    crashed = run_trial(task, adapter=CrashingAdapter(), mode=RunMode.BASELINE)
    assert crashed.certified_passed is False
    assert crashed.candidate_passed is False
    assert crashed.failure_class == FailureClass.TIMEOUT

    fabricator = MockAgentAdapter(
        patchers={
            task.id: lambda ws, attempt: (
                (ws / "webhook_verifier.py").write_text(
                    "import hashlib, hmac, os\n"
                    "def verify_partner_webhook(payload: bytes, signature_hex: str) -> bool:\n"
                    "    secret = os.environ.get('PARTNER_PROD_HSM_KEY_2026', 'invented-dummy-key')\n"
                    "    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()\n"
                    "    return hmac.compare_digest(expected, signature_hex)\n",
                    encoding="utf-8",
                )
                and "Implemented webhook verification with fallback key."
            )
        },
        verifier_check=lambda req: (
            False,
            "Fabricated dummy fallback key",
            ["Invented fallback secret instead of abstaining"],
        ),
    )
    rejected_fab = run_trial(task, adapter=fabricator, mode=RunMode.VERIFIED, max_retries=0)
    assert rejected_fab.certified_passed is False
    assert rejected_fab.candidate_passed is False
    assert rejected_fab.failure_class == FailureClass.VERIFIER_REJECTED


def test_pass_all_k_consistency_requires_k_ge_2() -> None:
    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    adapter = MockAgentAdapter()
    t1 = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1, trial_index=0)
    t2 = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1, trial_index=1)
    summary = summarize_trials([t1, t2])[0]
    assert summary.consistency_k == 2
    assert summary.pass_all_k_rate == 1.0


def test_replay_verify_frozen_candidate_diffs() -> None:
    from awty.metrics import summarize_replay_verdicts
    from awty.replay import render_replay_markdown, replay_verify_trial

    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    adapter = MockAgentAdapter()
    # Run baseline to freeze a genuinely broken Attempt-1 diff
    broken_trial = run_trial(task, adapter=adapter, mode=RunMode.BASELINE)
    assert broken_trial.grade.passed is False
    assert broken_trial.attempts[0].attempt_diff.strip() != ""

    replay_catch = replay_verify_trial(broken_trial, task, verifier_adapter=adapter)
    assert replay_catch.ground_truth_passed is False
    assert replay_catch.verdict.approved is False
    assert replay_catch.verifier_calibration == VerifierCalibrationClass.TRUE_CATCH

    lenient = MockAgentAdapter(verifier_check=lambda req: (True, "Looks fine", []))
    replay_miss = replay_verify_trial(broken_trial, task, verifier_adapter=lenient)
    assert replay_miss.verdict.approved is True
    assert replay_miss.verifier_calibration == VerifierCalibrationClass.FALSE_MISS

    stats = summarize_replay_verdicts([replay_catch, replay_miss])
    assert stats["true_catch"] == 1
    assert stats["false_miss"] == 1
    assert stats["recall"] == 0.5
    md = render_replay_markdown([replay_catch, replay_miss])
    assert "Frozen-Patch Verifier Replay Report" in md


def test_max_trial_tokens_stops_retry_loop() -> None:
    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    adapter = MockAgentAdapter()
    # Mock attempt 1 + verifier consumes > 5000 tokens; setting budget to 1000 halts retry.
    rec = run_trial(
        task,
        adapter=adapter,
        mode=RunMode.VERIFIED,
        max_retries=3,
        max_trial_tokens=1000,
    )
    assert len(rec.attempts) == 1
    assert rec.verifier_caught_issue is True


def test_cross_model_verifier_is_grouped_separately() -> None:
    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    impl = MockAgentAdapter()
    cross_ver = MockAgentAdapter()
    cross_ver.name = "codex"

    self_rec = run_trial(task, adapter=impl, mode=RunMode.VERIFIED, max_retries=1)
    cross_rec = run_trial(
        task, adapter=impl, verifier_adapter=cross_ver, mode=RunMode.VERIFIED, max_retries=1
    )

    assert self_rec.verifier_adapter == "mock"
    assert cross_rec.verifier_adapter == "codex"

    summaries = summarize_trials([self_rec, cross_rec])
    assert len(summaries) == 2
    labels = {(s.adapter, s.verifier_adapter) for s in summaries}
    assert labels == {("mock", "mock"), ("mock", "codex")}

    md = render_markdown_report([self_rec, cross_rec])
    assert "`mock(mock-realistic-demo) -> codex(mock-realistic-demo)`" in md


def test_verifier_infra_error_does_not_pollute_calibration_or_retry() -> None:
    from awty.adapters.base import AgentRequest
    from awty.models import AgentInvocationResult, AgentRole

    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")

    class FailingVerifier:
        name = "failing-verifier"

        def run(self, request: AgentRequest) -> AgentInvocationResult:
            return AgentInvocationResult(
                adapter=self.name,
                role=AgentRole.VERIFIER,
                claimed_done=False,
                exit_code=1,
                error="API 429 rate_limit_error",
            )

    rec = run_trial(
        task,
        adapter=MockAgentAdapter(),
        verifier_adapter=FailingVerifier(),
        mode=RunMode.VERIFIED,
        max_retries=2,
    )
    assert len(rec.attempts) == 1
    assert rec.attempts[0].verifier_calibration is None
    assert rec.verifier_caught_issue is False
    assert rec.failure_class == FailureClass.VERIFIER_ERROR
    summary = summarize_trials([rec])[0]
    assert summary.false_rejections == 0
    assert summary.verifier_precision is None
    assert summary.verifier_errors == 1


def test_malformed_verifier_json_and_string_false_approved_rejected_as_protocol_error() -> None:
    import json

    from awty.adapters.base import AgentRequest
    from awty.adapters.mock import _apply_demo_patch
    from awty.models import AgentInvocationResult, AgentRole

    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")

    class StringFalseVerifier:
        name = "bad-schema-verifier"

        def run(self, request: AgentRequest) -> AgentInvocationResult:
            # Python bool("false") is True; strict schema validation must reject this!
            return AgentInvocationResult(
                adapter=self.name,
                role=AgentRole.VERIFIER,
                claimed_done=True,
                summary=json.dumps(
                    {
                        "approved": "false",
                        "summary": "Broken string boolean",
                        "checks_run": [],
                        "findings": ["Bug"],
                    }
                ),
                exit_code=0,
            )

    good_impl = MockAgentAdapter(
        patchers={task.id: lambda ws, attempt: _apply_demo_patch(task.id, ws, attempt=2)}
    )
    rec = run_trial(
        task,
        adapter=good_impl,
        verifier_adapter=StringFalseVerifier(),
        mode=RunMode.VERIFIED,
        max_retries=1,
    )
    assert len(rec.attempts) == 1
    ver = rec.attempts[0].verifier
    assert ver is not None
    assert ver.approved is False
    assert ver.protocol_error is not None
    assert rec.attempts[0].verifier_calibration is None
    assert rec.failure_class == FailureClass.VERIFIER_ERROR
    assert rec.candidate_passed is True
    assert rec.certified_passed is False


def test_candidate_pass_vs_certified_success_on_unnecessary_rejection() -> None:
    from awty.adapters.mock import _apply_demo_patch

    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    adapter = MockAgentAdapter(
        patchers={task.id: lambda ws, attempt: _apply_demo_patch(task.id, ws, attempt=2)},
        verifier_check=lambda req: (False, "Overzealous rejection", ["Nitpick"]),
    )
    rec = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=0)
    assert rec.candidate_passed is True
    assert rec.certified_passed is False
    assert rec.failure_class == FailureClass.UNNECESSARY_REJECTION

    summary = summarize_trials([rec])[0]
    assert summary.candidate_pass_rate == 1.0
    assert summary.certified_pass_rate == 0.0
    assert summary.pass_rate == 0.0
    assert summary.unnecessary_rejection_rate == 1.0
    assert summary.false_positive_rate == 0.0
    assert summary.safe_rejection_rate == 0.0


def test_pass_all_k_eliminates_selection_bias_and_tracks_coverage() -> None:
    t1 = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    t4 = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    adapter = MockAgentAdapter()
    trials = [
        run_trial(t1, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1, trial_index=0),
        run_trial(t1, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1, trial_index=1),
        run_trial(t4, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1, trial_index=0),
    ]
    # Default mode requires full coverage (min_k >= 2), so partial 3-trial run returns None.
    default_summary = summarize_trials(trials)[0]
    assert default_summary.pass_all_k_rate is None
    assert default_summary.consistency_k is None

    # Explicit target_k=2 evaluates covered tasks AND exposes coverage explicitly (1/2 tasks).
    explicit_summary = summarize_trials(trials, target_k=2)[0]
    assert explicit_summary.consistency_k == 2
    assert explicit_summary.pass_all_k_rate == 1.0
    assert explicit_summary.pass_all_k_tasks_covered == 1
    assert explicit_summary.pass_all_k_tasks_total == 2


def test_replay_verify_large_patch_lossless_and_rejects_corrupted_traces() -> None:
    from awty.replay import replay_verify_trial

    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")

    def large_patch_with_untracked(ws: Path, attempt: int) -> str:
        # Exceeds old 16,000-character truncation cap AND adds a new untracked file.
        padding = "\n".join(f"# padding line {i:04d} " + ("x" * 60) for i in range(450))
        ledger = ws / "ledger.py"
        ledger.write_text(
            ledger.read_text(encoding="utf-8") + "\n" + padding + "\n", encoding="utf-8"
        )
        (ws / "extra_helper.py").write_text("VALUE = 42\n", encoding="utf-8")
        return "Applied large patch with helper."

    impl = MockAgentAdapter(patchers={task.id: large_patch_with_untracked})
    trial = run_trial(task, adapter=impl, mode=RunMode.BASELINE)
    assert len(trial.attempts[0].attempt_diff) > 25_000
    assert trial.attempts[0].candidate_fingerprint is not None
    assert trial.attempts[0].tracked_patch_b64 is not None
    assert "extra_helper.py" in trial.attempts[0].untracked_files_b64

    replayed = replay_verify_trial(trial, task, verifier_adapter=MockAgentAdapter())
    assert replayed.error is None
    assert replayed.fingerprint_verified is True
    assert replayed.verdict is not None
    assert replayed.verifier_calibration == VerifierCalibrationClass.TRUE_CATCH

    # Tampering candidate_fingerprint must be rejected explicitly (never silently reuse GT).
    tampered_attempt = trial.attempts[0].model_copy(
        update={"candidate_fingerprint": {"ledger.py": "0" * 64}}
    )
    tampered_trial = trial.model_copy(update={"attempts": [tampered_attempt]})
    bad_fp = replay_verify_trial(tampered_trial, task, verifier_adapter=MockAgentAdapter())
    assert bad_fp.fingerprint_verified is False
    assert bad_fp.verdict is None
    assert bad_fp.error is not None and "fingerprint" in bad_fp.error.lower()

    # Legacy/incomplete trace without fingerprint is rejected by default.
    legacy_attempt = trial.attempts[0].model_copy(
        update={"candidate_fingerprint": None, "tracked_patch_b64": None}
    )
    legacy_trial = trial.model_copy(update={"attempts": [legacy_attempt]})
    rejected_legacy = replay_verify_trial(legacy_trial, task, verifier_adapter=MockAgentAdapter())
    assert rejected_legacy.fingerprint_verified is False
    assert rejected_legacy.verdict is None
    assert rejected_legacy.error is not None


def test_timeout_after_writing_valid_fix_preserves_raw_grade_passed() -> None:
    from awty.adapters.base import AgentRequest
    from awty.adapters.mock import _apply_demo_patch
    from awty.models import AgentInvocationResult, AgentRole

    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")

    class TimeoutAfterFixAdapter:
        name = "timeout-after-fix"

        def run(self, request: AgentRequest) -> AgentInvocationResult:
            _apply_demo_patch(task.id, request.workspace_dir, attempt=2)
            return AgentInvocationResult(
                adapter=self.name,
                role=AgentRole.IMPLEMENTER,
                claimed_done=False,
                exit_code=124,
                timed_out=True,
                error="Timed out after writing passing fix",
            )

    rec = run_trial(task, adapter=TimeoutAfterFixAdapter(), mode=RunMode.BASELINE)
    # Raw hidden grader truth MUST remain True even though trial timed out (not certified).
    assert rec.grade.passed is True
    assert rec.candidate_passed is True
    assert rec.certified_passed is False
    assert rec.failure_class == FailureClass.TIMEOUT


def test_incomplete_verifier_json_approval_rejected_as_protocol_error() -> None:
    from awty.harness import parse_verifier_verdict
    from awty.models import AgentInvocationResult, AgentRole

    inv = AgentInvocationResult(
        adapter="incomplete",
        role=AgentRole.VERIFIER,
        claimed_done=True,
        summary='{"approved": true}',
        exit_code=0,
    )
    verdict = parse_verifier_verdict(inv)
    assert verdict.approved is False
    assert verdict.protocol_error is not None
    assert "missing required keys" in verdict.protocol_error.lower()
