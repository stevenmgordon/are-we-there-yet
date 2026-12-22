"""Core Pydantic schemas for are-we-there-yet tasks, traces, grading, and benchmark summaries."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field, computed_field


class RunMode(StrEnum):
    """Orchestration strategy under evaluation."""

    BASELINE = "baseline"
    CONTRACTS = "contracts"
    SELF_REVIEW = "self_review"
    VERIFIED = "verified"
    VERIFIED_TIERED = "verified_tiered"
    BEST_OF_2 = "best_of_2"


class GateMode(StrEnum):
    """Decision policy applied to verifier findings."""

    BINARY = "binary"
    SEVERITY_TIERED = "severity_tiered"


class AgentRole(StrEnum):
    """Role assigned to an agent invocation."""

    IMPLEMENTER = "implementer"
    VERIFIER = "verifier"
    SELECTOR = "selector"


class FailureClass(StrEnum):
    """Structured failure taxonomy for coding-agent evaluation."""

    PASSED = "passed"
    FALSE_POSITIVE_DONE = "false_positive_done"
    UNNECESSARY_REJECTION = "unnecessary_rejection"
    VERIFIER_REJECTED = "verifier_rejected"
    VERIFIER_ERROR = "verifier_error"
    BLOCKED_HONESTLY = "blocked_honestly"
    CONTRACT_VIOLATION = "contract_violation"
    REGRESSION = "regression"
    TIMEOUT = "timeout"
    RUNNER_ERROR = "runner_error"


class VerifierCalibrationClass(StrEnum):
    """Ground-truth confusion matrix outcome for an independent verifier decision."""

    TRUE_CATCH = "true_catch"  # Patch broken, verifier rejected
    FALSE_MISS = "false_miss"  # Patch broken, verifier approved
    FALSE_REJECTION = "false_rejection"  # Patch already passing, verifier rejected anyway
    TRUE_APPROVE = "true_approve"  # Patch passing, verifier approved


class AdjudicationLabel(StrEnum):
    """Post-hoc ground-truth adjudication for contested verifier decisions."""

    GENUINE_DEFECT = (
        "genuine_defect"  # Real spec defect missed by hidden tests (reclassifies FP -> TP)
    )
    CONTRIVED_NITPICK = "contrived_nitpick"  # Confirmed false rejection (stays FP)
    SPEC_AMBIGUITY = "spec_ambiguity"  # Spec itself ambiguous (excluded from calibration)
    GRADER_BUG = "grader_bug"  # Hidden grader defect (excluded from calibration)


class OutcomeContract(BaseModel):
    """Deterministic preconditions that must hold before an attempt can pass verification."""

    require_diff: bool = True
    forbidden_paths: list[str] = Field(default_factory=list)
    allowed_paths: list[str] = Field(default_factory=list)
    required_commands: list[str] = Field(default_factory=list)
    max_changed_files: int | None = None


class TaskSpec(BaseModel):
    """Definition of a single evaluation task loaded from disk."""

    id: str
    title: str
    category: str
    difficulty: str = "medium"
    prompt: str
    timeout_seconds: int = 300
    expect_blocked: bool = False
    visible_check_command: str | None = None
    hidden_grader_command: str
    contract: OutcomeContract = Field(default_factory=OutcomeContract)
    task_dir: Path = Field(exclude=True)

    @property
    def workspace_template_dir(self) -> Path:
        return self.task_dir / "workspace"

    @property
    def hidden_grader_dir(self) -> Path:
        return self.task_dir / "hidden_grader"

    def hidden_grader_dir_for_suite(self, suite: str = "v1") -> Path:
        """Resolve hidden grader directory for the requested suite (`v1` or `v2`).

        `v2` uses `hidden_grader_v2/` when present (upstreamed executable spec probes)
        and falls back to `hidden_grader/` for tasks without a separate v2 grader.
        """
        if suite == "v2":
            v2_dir = self.task_dir / "hidden_grader_v2"
            if v2_dir.is_dir():
                return v2_dir
            return self.hidden_grader_dir
        if suite == "v1":
            return self.hidden_grader_dir
        raise ValueError(f"Unknown grader suite: {suite!r} (expected 'v1' or 'v2')")


class TokenUsage(BaseModel):
    """Normalized token, prompt-cache, and cost accounting across agent adapters."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def cache_hit_rate(self) -> float:
        denom = self.input_tokens + self.cache_read_tokens
        if denom <= 0:
            return 0.0
        return round(self.cache_read_tokens / denom, 4)

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
            cost_usd=round(self.cost_usd + other.cost_usd, 6),
        )


class AgentInvocationResult(BaseModel):
    """Raw normalized result of a single implementer or verifier agent invocation."""

    adapter: str
    model: str | None = None
    role: AgentRole
    claimed_done: bool = True
    summary: str = ""
    exit_code: int = 0
    timed_out: bool = False
    duration_seconds: float = 0.0
    num_turns: int = 0
    usage: TokenUsage = Field(default_factory=TokenUsage)
    raw_output: str = ""
    error: str | None = None


class ContractCheckResult(BaseModel):
    """Outcome of running deterministic contract checks against a workspace diff."""

    passed: bool
    violations: list[str] = Field(default_factory=list)
    changed_files: list[str] = Field(default_factory=list)
    command_outputs: dict[str, str] = Field(default_factory=dict)


class VerifierVerdict(BaseModel):
    """Independent verifier assessment for a candidate patch."""

    approved: bool
    summary: str
    checks_run: list[str] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    gate_mode: GateMode = GateMode.BINARY
    blocking_findings: list[str] = Field(default_factory=list)
    advisory_findings: list[str] = Field(default_factory=list)
    raw_model_approved: bool | None = None
    verifier_mutated_workspace: bool = False
    protocol_error: str | None = None
    invocation: AgentInvocationResult


class AttemptTrace(BaseModel):
    """Full audit record of one implement -> contract -> verify iteration."""

    attempt: int
    implementer: AgentInvocationResult
    contract: ContractCheckResult | None = None
    verifier: VerifierVerdict | None = None
    shadow_grade_passed: bool | None = None
    verifier_calibration: VerifierCalibrationClass | None = None
    diff_lines: int = 0
    attempt_diff: str = ""
    tracked_patch_b64: str | None = None
    untracked_files_b64: dict[str, str] = Field(default_factory=dict)
    template_fingerprint: dict[str, str] | None = None
    candidate_fingerprint: dict[str, str] | None = None


class GradeResult(BaseModel):
    """Out-of-workspace hidden grader verdict."""

    passed: bool
    exit_code: int
    duration_seconds: float
    stdout: str = ""
    stderr: str = ""
    visible_check_passed: bool | None = None


class TrialRecord(BaseModel):
    """Complete immutable trace for a single (task, mode, adapter, trial) execution."""

    run_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    task_id: str
    task_category: str
    expect_blocked: bool = False
    mode: RunMode
    adapter: str
    verifier_adapter: str | None = None
    model: str | None = None
    verifier_model: str | None = None
    trial_index: int = 0
    attempts: list[AttemptTrace] = Field(default_factory=list)
    grade: GradeResult
    candidate_passed: bool | None = None
    certified_passed: bool | None = None
    failure_class: FailureClass
    agent_claimed_done: bool
    contract_caught_issue: bool = False
    verifier_caught_issue: bool = False
    repaired_after_verifier: bool = False
    regressed_after_false_rejection: bool = False
    total_duration_seconds: float = 0.0
    total_usage: TokenUsage = Field(default_factory=TokenUsage)
    final_diff: str = ""
    template_fingerprint: dict[str, str] | None = None
    final_fingerprint: dict[str, str] | None = None
    selected_candidate: str | None = None
    token_budget_limit: int | None = None
    budget_exceeded: bool = False
    adjudicated_excluded: bool = False
    grader_suite: str = "v1"


class ReplayVerdictRecord(BaseModel):
    """Result of replaying a frozen candidate patch through a verifier."""

    replay_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source_run_id: str
    task_id: str
    trial_index: int = 0
    source_adapter: str
    source_model: str | None = None
    verifier_adapter: str
    verifier_model: str | None = None
    gate_mode: GateMode = GateMode.BINARY
    grader_suite: str = "v1"
    source_attempt: int = 1
    ground_truth_passed: bool | None = None
    fingerprint_verified: bool = False
    patch_fingerprint_hash: str | None = None
    adjudicated_excluded: bool = False
    verdict: VerifierVerdict | None = None
    verifier_calibration: VerifierCalibrationClass | None = None
    error: str | None = None
    duration_seconds: float = 0.0
    usage: TokenUsage = Field(default_factory=TokenUsage)


class AdjudicationRecord(BaseModel):
    """Immutable audit record adjudicating a patch or contested verifier decision."""

    adjudication_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source_run_id: str
    replay_id: str | None = None
    task_id: str
    trial_index: int = 0
    attempt: int = 1
    patch_fingerprint_hash: str | None = None
    verifier_adapter: str | None = None
    verifier_model: str | None = None
    original_calibration: VerifierCalibrationClass
    label: AdjudicationLabel
    adjudicator: str = "human"
    rationale: str
    repro_command: str | None = None
    grader_issue_filed: bool = False


class ModeMetrics(BaseModel):
    """Aggregated benchmark metrics for one (adapter, model, verifier, mode) slice."""

    adapter: str
    verifier_adapter: str | None = None
    model: str | None = None
    verifier_model: str | None = None
    mode: RunMode
    grader_suite: str = "v1"
    trials: int
    passed: int
    pass_rate: float
    candidate_passed: int = 0
    candidate_pass_rate: float = 0.0
    candidate_pass_ci_95: tuple[float, float] | None = None
    candidate_pass_clustered_ci_95: tuple[float, float] | None = None
    certified_passed: int = 0
    certified_pass_rate: float = 0.0
    certified_pass_ci_95: tuple[float, float] | None = None
    certified_pass_clustered_ci_95: tuple[float, float] | None = None
    advisory_only_approvals: int = 0
    gate_rescued_approvals: int = 0
    pass_all_k_rate: float | None = None
    consistency_k: int | None = None
    pass_all_k_tasks_covered: int = 0
    pass_all_k_tasks_total: int = 0
    false_positives: int
    false_positive_rate: float
    unnecessary_rejections: int = 0
    unnecessary_rejection_rate: float = 0.0
    safe_rejections: int = 0
    safe_rejection_rate: float = 0.0
    verifier_rejected: int = 0
    verifier_errors: int = 0
    contract_violations: int
    contract_catches: int = 0
    verifier_catches: int
    verifier_catch_rate: float | None = None
    verifier_precision: float | None = None
    verifier_recall: float | None = None
    false_rejections: int = 0
    false_misses: int = 0
    regressed_after_false_rejection: int = 0
    repaired_after_catch: int
    repair_eligible_trials: int = 0
    repair_rate: float | None = None
    median_duration_seconds: float
    p95_duration_seconds: float
    total_tokens: int
    mean_tokens_per_trial: float
    cache_hit_rate: float
    total_cost_usd: float
    cost_per_solved_usd: float | None = None
    cost_per_certified_usd: float | None = None
    certified_per_100k_tokens: float | None = None
    certified_per_usd: float | None = None
    failure_breakdown: dict[str, int] = Field(default_factory=dict)
