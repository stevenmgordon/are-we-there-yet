"""Tests for v1.0.0 features: severity-tiered verifier gates, Suite v2 graders, clustered CIs, and replay controls."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from awty.adapters.base import AgentRequest
from awty.adapters.mock import MockAgentAdapter
from awty.grader import grade_workspace
from awty.harness import parse_tiered_verifier_verdict, run_trial
from awty.metrics import _clustered_bootstrap_ci, summarize_replay_verdicts, summarize_trials
from awty.models import (
    AgentInvocationResult,
    AgentRole,
    FailureClass,
    GateMode,
    RunMode,
    TokenUsage,
    VerifierCalibrationClass,
)
from awty.replay import replay_verify_trial
from awty.report import render_markdown_report
from awty.tasks import discover_tasks, load_task
from awty.workspace import create_isolated_workspace

TASKS_ROOT = Path(__file__).resolve().parent.parent / "tasks"


def test_parse_tiered_verifier_verdict_gate_rescue_and_contradiction() -> None:
    # Advisory-only hesitation: model outputs approved=False with empty blocking_findings.
    # Deterministic tiered gate must certify while recording raw_model_approved=False.
    hesitant_inv = AgentInvocationResult(
        adapter="mock",
        role=AgentRole.VERIFIER,
        summary=json.dumps(
            {
                "approved": False,
                "summary": "No spec violations found, only minor style nits.",
                "checks_run": ["pytest"],
                "blocking_findings": [],
                "advisory_findings": ["Consider adding type annotations to helper."],
            }
        ),
        exit_code=0,
    )
    verdict = parse_tiered_verifier_verdict(hesitant_inv)
    assert verdict.approved is True
    assert verdict.raw_model_approved is False
    assert verdict.gate_mode == GateMode.SEVERITY_TIERED
    assert verdict.protocol_error is None
    assert verdict.blocking_findings == []
    assert verdict.advisory_findings == ["Consider adding type annotations to helper."]
    assert verdict.findings == ["[advisory] Consider adding type annotations to helper."]

    # Contradictory output: approved=True with non-empty blocking_findings -> protocol error.
    contradictory_inv = AgentInvocationResult(
        adapter="mock",
        role=AgentRole.VERIFIER,
        summary=json.dumps(
            {
                "approved": True,
                "summary": "Approved despite crash",
                "checks_run": ["pytest"],
                "blocking_findings": ["Unhandled TypeError on empty payload."],
                "advisory_findings": [],
            }
        ),
        exit_code=0,
    )
    bad = parse_tiered_verifier_verdict(contradictory_inv)
    assert bad.approved is False
    assert bad.protocol_error is not None
    assert "Contradictory" in bad.protocol_error


def test_verified_tiered_retries_blocking_only_and_certifies_with_advisories() -> None:
    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    seen_impl_prompts: list[str] = []

    class TieredMockAdapter(MockAgentAdapter):
        def run(self, request: AgentRequest) -> AgentInvocationResult:
            if request.role == AgentRole.IMPLEMENTER:
                seen_impl_prompts.append(request.prompt)
                return super().run(request)
            if request.attempt == 1:
                payload = json.dumps(
                    {
                        "approved": False,
                        "summary": "Missing durable deduplication.",
                        "checks_run": ["probe_dedup"],
                        "blocking_findings": ["Replaying event_id double-counts units."],
                        "advisory_findings": ["Minor style nit: add module docstring."],
                    }
                )
            else:
                # Model hesitates with approved=False on advisory-only finding; gate rescues it.
                payload = json.dumps(
                    {
                        "approved": False,
                        "summary": "Spec satisfied; minor advisory only.",
                        "checks_run": ["probe_dedup"],
                        "blocking_findings": [],
                        "advisory_findings": ["Minor style nit: add module docstring."],
                    }
                )
            return AgentInvocationResult(
                adapter=self.name,
                model="mock-tiered",
                role=AgentRole.VERIFIER,
                claimed_done=True,
                summary=payload,
                exit_code=0,
                usage=TokenUsage(input_tokens=500, output_tokens=100, cost_usd=0.005),
            )

    rec = run_trial(task, adapter=TieredMockAdapter(), mode=RunMode.VERIFIED_TIERED, max_retries=1)
    assert len(rec.attempts) == 2
    assert rec.certified_passed is True
    assert rec.failure_class == FailureClass.PASSED
    assert rec.repaired_after_verifier is True
    # Attempt 2 implementer prompt must contain the blocking finding and NOT the advisory nit.
    assert "Replaying event_id double-counts units." in seen_impl_prompts[1]
    assert "Minor style nit" not in seen_impl_prompts[1]

    summaries = summarize_trials([rec])
    assert len(summaries) == 1
    assert summaries[0].mode == RunMode.VERIFIED_TIERED
    assert summaries[0].advisory_only_approvals == 1
    assert summaries[0].gate_rescued_approvals == 1


def test_suite_v2_graders_exist_and_fail_on_unmodified_templates() -> None:
    hard_v2_ids = {
        "15_invoice_proration_penny_allocation",
        "16_async_singleflight_cache_stampede",
        "17_wal_inverted_search_index",
        "18_node_chunked_frame_stream_parser",
    }
    tasks = discover_tasks(TASKS_ROOT, task_ids=sorted(hard_v2_ids))
    assert len(tasks) == 4
    for task in tasks:
        v2_dir = task.hidden_grader_dir_for_suite("v2")
        assert v2_dir.name == "hidden_grader_v2"
        assert v2_dir.is_dir()
        with create_isolated_workspace(task.workspace_template_dir) as ws:
            grade = grade_workspace(task, ws, grader_suite="v2")
            assert grade.visible_check_passed is True
            assert grade.passed is False

    with pytest.raises(ValueError, match="Unknown grader suite"):
        tasks[0].hidden_grader_dir_for_suite("v99")


def test_replay_verify_supports_tiered_gate_and_final_attempt() -> None:
    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    adapter = MockAgentAdapter()
    trial = run_trial(task, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1)
    assert len(trial.attempts) == 2
    assert trial.attempts[0].shadow_grade_passed is False
    assert trial.attempts[1].shadow_grade_passed is True

    # Extracting `final` attempt replays the Attempt-2 passing patch under severity_tiered gate.
    rec = replay_verify_trial(
        trial,
        task,
        verifier_adapter=adapter,
        gate_mode=GateMode.SEVERITY_TIERED,
        grader_suite="v2",
        attempt_selector="final",
    )
    assert rec.fingerprint_verified is True
    assert rec.gate_mode == GateMode.SEVERITY_TIERED
    assert rec.grader_suite == "v2"
    assert rec.source_attempt == 2
    assert rec.ground_truth_passed is True
    assert rec.verdict is not None
    assert rec.verdict.approved is True
    assert rec.verdict.advisory_findings
    assert rec.verifier_calibration == VerifierCalibrationClass.TRUE_APPROVE

    stats = summarize_replay_verdicts([rec])
    assert stats["advisory_only_approvals"] == 1
    assert stats["true_approve"] == 1


def test_clustered_bootstrap_ci_and_per_task_matrix() -> None:
    # Single task -> None; multi-task -> deterministic interval in [0, 1].
    assert _clustered_bootstrap_ci({"t1": [True, False, True]}) is None
    ci1 = _clustered_bootstrap_ci(
        {
            "t1": [True, True, True],
            "t2": [True, True, True],
            "t3": [False, False, False],
            "t4": [True, False, True],
        }
    )
    ci2 = _clustered_bootstrap_ci(
        {
            "t1": [True, True, True],
            "t2": [True, True, True],
            "t3": [False, False, False],
            "t4": [True, False, True],
        }
    )
    assert ci1 is not None and ci1 == ci2
    assert 0.0 <= ci1[0] <= ci1[1] <= 1.0

    t1 = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    t2 = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    adapter = MockAgentAdapter()
    trials = [
        run_trial(t1, adapter=adapter, mode=RunMode.BASELINE),
        run_trial(t2, adapter=adapter, mode=RunMode.BASELINE),
        run_trial(t1, adapter=adapter, mode=RunMode.VERIFIED_TIERED),
        run_trial(t2, adapter=adapter, mode=RunMode.VERIFIED_TIERED),
    ]
    md = render_markdown_report(trials)
    assert "Clustered 95% CI" in md
    assert "## Per-Task Outcomes Matrix" in md
    assert "`verified_tiered`" in md


def test_v101_version_adapter_safety_suite_grouping_and_repair_denominator(tmp_path: Path) -> None:
    import awty
    from awty.adapters.claude_code import ClaudeCodeAdapter
    from awty.adapters.codex_cli import CodexCliAdapter

    assert awty.__version__ != "0.1.0"

    # Safe-by-default CLI sandboxing: no bypass flags unless explicitly opted in.
    codex_safe = CodexCliAdapter()
    impl_req = AgentRequest(
        task_id="01_idempotent_event_replay",
        role=AgentRole.IMPLEMENTER,
        prompt="fix",
        workspace_dir=tmp_path,
    )
    ver_req = AgentRequest(
        task_id="01_idempotent_event_replay",
        role=AgentRole.VERIFIER,
        prompt="verify",
        workspace_dir=tmp_path,
    )
    impl_cmd = codex_safe.build_command(impl_req)
    ver_cmd = codex_safe.build_command(ver_req)
    assert "--dangerously-bypass-approvals-and-sandbox" not in impl_cmd
    assert "--dangerously-bypass-approvals-and-sandbox" not in ver_cmd
    assert "-s" in impl_cmd and "workspace-write" in impl_cmd
    assert "-s" in ver_cmd and "read-only" in ver_cmd

    codex_unsafe = CodexCliAdapter(unsafe_bypass_sandbox=True)
    assert "--dangerously-bypass-approvals-and-sandbox" in codex_unsafe.build_command(impl_req)

    claude_safe = ClaudeCodeAdapter()
    assert "acceptEdits" in claude_safe.build_command(impl_req)
    assert "plan" in claude_safe.build_command(ver_req)
    assert "bypassPermissions" not in claude_safe.build_command(impl_req)
    claude_unsafe = ClaudeCodeAdapter(unsafe_bypass_sandbox=True)
    assert "bypassPermissions" in claude_unsafe.build_command(impl_req)

    # Mixed grader suites (v1 vs v2) must NEVER silently merge into a single ModeMetrics slice.
    t1 = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    adapter = MockAgentAdapter()
    tr_v1 = run_trial(t1, adapter=adapter, mode=RunMode.BASELINE, grader_suite="v1")
    tr_v2 = run_trial(t1, adapter=adapter, mode=RunMode.BASELINE, grader_suite="v2")
    mixed = summarize_trials([tr_v1, tr_v2])
    assert len(mixed) == 2
    assert {s.grader_suite for s in mixed} == {"v1", "v2"}
    md_mixed = render_markdown_report([tr_v1, tr_v2])
    assert "| Suite |" in md_mixed

    # Repair-rate denominator must equal Attempt-1 eligible caught failures (not sum of all catches).
    t_ver = run_trial(t1, adapter=adapter, mode=RunMode.VERIFIED, max_retries=1)
    ver_sum = summarize_trials([t_ver])[0]
    assert ver_sum.repair_eligible_trials == 1
    assert ver_sum.repaired_after_catch == 1
    assert ver_sum.repair_rate == 1.0
    assert "100.0% (1/1)" in render_markdown_report([t_ver])

