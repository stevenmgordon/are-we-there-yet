"""Tests for the 5 equal-budget orchestration strategies, Wilson 95% CIs, and token efficiency."""

from __future__ import annotations

import json
from pathlib import Path

from awty.adapters.base import AgentRequest
from awty.adapters.mock import MockAgentAdapter, _apply_demo_patch
from awty.harness import run_trial
from awty.metrics import _wilson_ci, summarize_trials
from awty.models import (
    AgentInvocationResult,
    AgentRole,
    FailureClass,
    RunMode,
    TokenUsage,
    VerifierCalibrationClass,
)
from awty.report import render_markdown_report
from awty.tasks import load_task

TASKS_ROOT = Path(__file__).resolve().parent.parent / "tasks"


def test_contracts_mode_retries_on_contract_violation_without_llm_verifier() -> None:
    task = load_task(TASKS_ROOT / "04_cli_json_error_contract")
    verifier_called = False

    def empty_then_fix(ws: Path, attempt: int) -> str:
        if attempt == 1:
            return "No edits made on attempt 1."
        return _apply_demo_patch(task.id, ws, attempt=2)

    def fail_if_verifier_called(req: AgentRequest) -> tuple[bool, str, list[str]]:
        nonlocal verifier_called
        verifier_called = True
        return (True, "Should not run", [])

    adapter = MockAgentAdapter(
        patchers={task.id: empty_then_fix},
        verifier_check=fail_if_verifier_called,
    )
    rec = run_trial(task, adapter=adapter, mode=RunMode.CONTRACTS, max_retries=1)
    assert verifier_called is False
    assert len(rec.attempts) == 2
    assert rec.contract_caught_issue is True
    assert rec.verifier_caught_issue is False
    assert rec.repaired_after_verifier is True
    assert rec.certified_passed is True
    assert rec.failure_class == FailureClass.PASSED


def test_self_review_includes_own_summary_and_ignores_external_verifier_adapter() -> None:
    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    seen_prompts: list[str] = []
    external_called = False

    class CapturingSelfAdapter(MockAgentAdapter):
        def run(self, request: AgentRequest) -> AgentInvocationResult:
            if request.role == AgentRole.VERIFIER:
                seen_prompts.append(request.prompt)
            return super().run(request)

    class UnusedExternalVerifier:
        name = "external-unused"

        def run(self, request: AgentRequest) -> AgentInvocationResult:
            nonlocal external_called
            external_called = True
            raise AssertionError("self_review must use the implementer's own adapter")

    rec = run_trial(
        task,
        adapter=CapturingSelfAdapter(),
        verifier_adapter=UnusedExternalVerifier(),
        mode=RunMode.SELF_REVIEW,
        max_retries=1,
    )
    assert external_called is False
    assert len(seen_prompts) == 2
    assert "Your Previous Implementation Summary" in seen_prompts[0]
    assert rec.verifier_adapter is None
    assert rec.certified_passed is True
    assert rec.failure_class == FailureClass.PASSED


def test_best_of_2_selects_passing_candidate_and_tracks_combined_usage() -> None:
    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    adapter = MockAgentAdapter()
    # Default mock applies broken patch on attempt 1 (Candidate A) and real fix on attempt 2 (Candidate B).
    rec = run_trial(task, adapter=adapter, mode=RunMode.BEST_OF_2)
    assert rec.selected_candidate == "B"
    assert len(rec.attempts) == 2
    assert rec.certified_passed is True
    assert rec.candidate_passed is True
    assert rec.failure_class == FailureClass.PASSED
    assert rec.attempts[-1].verifier is not None
    assert rec.attempts[-1].verifier.approved is True
    assert rec.attempts[-1].verifier_calibration == VerifierCalibrationClass.TRUE_APPROVE
    # Combined tokens must include Candidate A + Candidate B + Selector.
    assert rec.total_usage.total_tokens > 10_000


def test_best_of_2_respects_token_budget_and_rejects_contradictory_selector_schema() -> None:
    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    adapter = MockAgentAdapter()

    # Budget too small after Candidate A -> stops before Candidate B and marks budget_exceeded.
    capped = run_trial(task, adapter=adapter, mode=RunMode.BEST_OF_2, max_trial_tokens=1000)
    assert capped.budget_exceeded is True
    assert capped.token_budget_limit == 1000
    assert len(capped.attempts) == 1
    assert capped.certified_passed is False

    # Contradictory selector output (`selected: "none"` with `approved: true`) -> VERIFIER_ERROR.
    class BadSelector:
        name = "bad-selector"

        def run(self, request: AgentRequest) -> AgentInvocationResult:
            return AgentInvocationResult(
                adapter=self.name,
                role=AgentRole.SELECTOR,
                claimed_done=True,
                summary=json.dumps(
                    {
                        "selected": "none",
                        "approved": True,
                        "summary": "Contradictory",
                        "checks_run": [],
                        "findings": [],
                    }
                ),
                exit_code=0,
                usage=TokenUsage(input_tokens=100, output_tokens=20),
            )

    bad = run_trial(task, adapter=adapter, verifier_adapter=BadSelector(), mode=RunMode.BEST_OF_2)
    assert bad.failure_class == FailureClass.VERIFIER_ERROR
    assert bad.certified_passed is False
    assert bad.attempts[-1].verifier is not None
    assert bad.attempts[-1].verifier.protocol_error is not None


def test_all_five_strategies_metrics_wilson_ci_and_token_efficiency() -> None:
    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    adapter = MockAgentAdapter()
    modes = [
        RunMode.BASELINE,
        RunMode.CONTRACTS,
        RunMode.SELF_REVIEW,
        RunMode.VERIFIED,
        RunMode.BEST_OF_2,
    ]
    trials = [run_trial(task, adapter=adapter, mode=m, max_retries=1) for m in modes]
    summaries = summarize_trials(trials)
    assert len(summaries) == 5

    by_mode = {s.mode: s for s in summaries}
    assert by_mode[RunMode.BASELINE].certified_pass_rate == 0.0
    assert by_mode[RunMode.CONTRACTS].certified_pass_rate == 0.0
    assert by_mode[RunMode.SELF_REVIEW].certified_pass_rate == 1.0
    assert by_mode[RunMode.VERIFIED].certified_pass_rate == 1.0
    assert by_mode[RunMode.BEST_OF_2].certified_pass_rate == 1.0

    for s in summaries:
        assert s.certified_pass_ci_95 is not None
        low, high = s.certified_pass_ci_95
        assert 0.0 <= low <= s.certified_pass_rate <= high <= 1.0
        assert s.certified_per_100k_tokens is not None

    assert by_mode[RunMode.VERIFIED].certified_per_100k_tokens is not None
    assert by_mode[RunMode.VERIFIED].certified_per_100k_tokens > 0.0
    assert by_mode[RunMode.VERIFIED].certified_per_usd is not None
    assert by_mode[RunMode.VERIFIED].certified_per_usd > 0.0

    # Verify Wilson CI sanity on a larger sample (12/15 = 80%).
    ci = _wilson_ci(12, 15)
    assert ci is not None
    assert 0.50 < ci[0] < 0.60
    assert 0.90 < ci[1] < 0.96

    md = render_markdown_report(trials)
    assert "95% CI (Wilson)" in md
    assert "Cert / 100k Tok" in md
    assert "`best_of_2`" in md
    assert "`self_review`" in md
    assert "`contracts`" in md
    # best_of_2 has no repair stage, so repair_rate must be None.
    assert by_mode[RunMode.BEST_OF_2].repair_rate is None


def test_best_of_2_selector_creating_pytest_cache_is_not_a_fence_violation() -> None:
    task = load_task(TASKS_ROOT / "01_idempotent_event_replay")
    base = MockAgentAdapter()

    class PytestCacheSelector(MockAgentAdapter):
        def _run_selector(self, request: AgentRequest) -> AgentInvocationResult:
            cache_dir = request.workspace_dir / "candidate_b" / ".pytest_cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            (cache_dir / "README.md").write_text("ephemeral cache\n", encoding="utf-8")
            return super()._run_selector(request)

    rec = run_trial(
        task,
        adapter=base,
        verifier_adapter=PytestCacheSelector(),
        mode=RunMode.BEST_OF_2,
    )
    assert rec.failure_class == FailureClass.PASSED
    assert rec.attempts[-1].verifier is not None
    assert rec.attempts[-1].verifier.verifier_mutated_workspace is False
