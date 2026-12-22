"""Statistical aggregation for are-we-there-yet benchmark runs."""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict

from awty.models import (
    FailureClass,
    ModeMetrics,
    ReplayVerdictRecord,
    RunMode,
    TrialRecord,
    VerifierCalibrationClass,
)


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    lower = math.floor(idx)
    upper = math.ceil(idx)
    if lower == upper:
        return round(ordered[int(idx)], 3)
    weight = idx - lower
    return round(ordered[lower] * (1.0 - weight) + ordered[upper] * weight, 3)


def _wilson_ci(
    successes: int,
    n: int,
    *,
    z: float = 1.959963984540054,
) -> tuple[float, float] | None:
    """Compute the Wilson score 95% binomial confidence interval (low, high) in [0, 1]."""
    if n <= 0:
        return None
    p = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    low = max(0.0, round(center - margin, 4))
    high = min(1.0, round(center + margin, 4))
    return (low, high)


def _clustered_bootstrap_ci(
    by_task: dict[str, list[bool]],
    *,
    n_boot: int = 2000,
    seed: int = 42,
) -> tuple[float, float] | None:
    """Compute a deterministic task-clustered block-bootstrap 95% CI when >= 2 task clusters exist."""
    clusters = [outcomes for outcomes in by_task.values() if outcomes]
    num_clusters = len(clusters)
    if num_clusters < 2:
        return None
    rng = random.Random(seed)
    rates: list[float] = []
    for _ in range(n_boot):
        sampled_passes = 0
        sampled_total = 0
        for _ in range(num_clusters):
            cluster = clusters[rng.randrange(num_clusters)]
            sampled_passes += sum(1 for ok in cluster if ok)
            sampled_total += len(cluster)
        rates.append(sampled_passes / sampled_total if sampled_total > 0 else 0.0)
    rates.sort()
    low = round(rates[int(0.025 * (n_boot - 1))], 4)
    high = round(rates[int(0.975 * (n_boot - 1))], 4)
    return (low, high)


def _attempt1_failed_and_caught(trial: TrialRecord) -> bool:
    """Return True iff Attempt 1 actually failed and was caught by contract or verifier.

    Using Attempt-1-only eligibility ensures a single trial is never double-counted in
    the repair denominator and that a passing Attempt 1 regressing after a false
    rejection cannot inflate repair eligibility.
    """
    if not trial.attempts:
        return False
    first = trial.attempts[0]
    if first.contract is not None and not first.contract.passed:
        return True
    if first.shadow_grade_passed is False:
        if first.verifier_calibration == VerifierCalibrationClass.TRUE_CATCH:
            return True
        if (
            first.verifier is not None
            and not first.verifier.approved
            and not first.verifier.protocol_error
            and not first.verifier.verifier_mutated_workspace
        ):
            return True
    return first.shadow_grade_passed is None and trial.verifier_caught_issue


def summarize_trials(
    trials: list[TrialRecord],
    *,
    target_k: int | None = None,
) -> list[ModeMetrics]:
    """Compute per-(adapter, model, verifier, mode) reliability, verifier calibration, and cost/latency metrics.

    Separates:
    - Candidate correctness (`candidate_pass_rate`): final patch satisfied hidden grading.
    - Certified success (`certified_pass_rate` / `pass_rate`): pipeline approved a correct patch
      (or cleanly abstained on `expect_blocked` tasks).
    - False certification (`false_positive_rate`): pipeline approved an incorrect patch.
    - Unnecessary rejection (`unnecessary_rejection_rate`): pipeline withheld a correct patch.
    - Safe rejection (`safe_rejection_rate`): pipeline withheld an incorrect patch.

    For `Pass^k`, if `target_k` is omitted, only reports consistency when EVERY task in the slice
    has at least `k >= 2` trials (`min_k`), eliminating partial-run selection bias. When `target_k`
    is explicitly specified (`>= 2`), coverage (`covered / total_tasks`) is reported alongside it.
    """
    grouped: dict[
        tuple[str, str | None, str | None, str | None, RunMode, str], list[TrialRecord]
    ] = defaultdict(list)
    for trial in trials:
        ver_name: str | None = None
        ver_model: str | None = None
        if trial.mode in {RunMode.VERIFIED, RunMode.VERIFIED_TIERED, RunMode.BEST_OF_2}:
            ver_name = trial.verifier_adapter or trial.adapter
            ver_model = trial.verifier_model or trial.model
        grouped[
            (trial.adapter, trial.model, ver_name, ver_model, trial.mode, trial.grader_suite)
        ].append(trial)

    summaries: list[ModeMetrics] = []
    for (adapter, model, verifier_adapter, verifier_model, mode, grader_suite), group in sorted(
        grouped.items(),
        key=lambda kv: (
            kv[0][5],
            kv[0][0],
            kv[0][1] or "",
            kv[0][2] or "",
            kv[0][3] or "",
            kv[0][4].value,
        ),
    ):
        n = len(group)
        candidate_passed = sum(
            1
            for t in group
            if (t.candidate_passed if t.candidate_passed is not None else t.grade.passed)
        )
        certified_passed = sum(
            1
            for t in group
            if (
                t.certified_passed
                if t.certified_passed is not None
                else t.failure_class == FailureClass.PASSED
            )
        )
        false_positives = sum(
            1 for t in group if t.failure_class == FailureClass.FALSE_POSITIVE_DONE
        )
        unnecessary_rejections = sum(
            1
            for t in group
            if t.failure_class == FailureClass.UNNECESSARY_REJECTION and not t.adjudicated_excluded
        )
        verifier_rejected = sum(
            1 for t in group if t.failure_class == FailureClass.VERIFIER_REJECTED
        )
        verifier_errors = sum(1 for t in group if t.failure_class == FailureClass.VERIFIER_ERROR)
        contract_violations = sum(
            1 for t in group if t.failure_class == FailureClass.CONTRACT_VIOLATION
        )
        safe_rejections = verifier_rejected + contract_violations
        contract_catches = sum(1 for t in group if t.contract_caught_issue)
        repaired = sum(1 for t in group if t.repaired_after_verifier)
        regressed_fp = sum(1 for t in group if t.regressed_after_false_rejection)

        # Pass^k consistency & task-clustered CIs without silent selection bias.
        by_task: dict[str, list[bool]] = defaultdict(list)
        cand_by_task: dict[str, list[bool]] = defaultdict(list)
        for t in group:
            is_cert = (
                t.certified_passed
                if t.certified_passed is not None
                else t.failure_class == FailureClass.PASSED
            )
            is_cand = t.candidate_passed if t.candidate_passed is not None else t.grade.passed
            by_task[t.task_id].append(is_cert)
            cand_by_task[t.task_id].append(is_cand)

        total_tasks = len(by_task)
        pass_all_k_rate: float | None = None
        consistency_k: int | None = None
        covered_tasks = 0

        if target_k is not None:
            if target_k >= 2 and total_tasks > 0:
                eligible = [
                    outcomes[:target_k]
                    for outcomes in by_task.values()
                    if len(outcomes) >= target_k
                ]
                covered_tasks = len(eligible)
                if eligible:
                    tasks_all_passed = sum(1 for outcomes in eligible if all(outcomes))
                    pass_all_k_rate = round(tasks_all_passed / len(eligible), 4)
                    consistency_k = target_k
        elif total_tasks > 0:
            common_k = min(len(v) for v in by_task.values())
            if common_k >= 2:
                eligible = [outcomes[:common_k] for outcomes in by_task.values()]
                tasks_all_passed = sum(1 for outcomes in eligible if all(outcomes))
                pass_all_k_rate = round(tasks_all_passed / len(eligible), 4)
                consistency_k = common_k
                covered_tasks = total_tasks

        # Verifier confusion matrix & severity-tiered telemetry across verifier decisions.
        tp = fp = fn = 0
        advisory_only_approvals = 0
        gate_rescued_approvals = 0
        for t in group:
            for att in t.attempts:
                if att.verifier_calibration == VerifierCalibrationClass.TRUE_CATCH:
                    tp += 1
                elif att.verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION:
                    fp += 1
                elif att.verifier_calibration == VerifierCalibrationClass.FALSE_MISS:
                    fn += 1
                if att.verifier is not None and att.verifier.approved:
                    if att.verifier.advisory_findings and not att.verifier.blocking_findings:
                        advisory_only_approvals += 1
                    if att.verifier.raw_model_approved is False:
                        gate_rescued_approvals += 1

        verifier_precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
        verifier_recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None

        # Uninflated catch count: true verifier catches only (never false rejections or contracts).
        verifier_true_catches = (
            tp if (tp + fp + fn) > 0 else sum(1 for t in group if t.verifier_caught_issue)
        )

        # Repair denominator: trials where Attempt 1 actually failed and was caught
        # (never double-counting multi-attempt catches and never counting Attempt-1 passes
        # that regressed after a false rejection; undefined for baseline / best_of_2).
        repair_eligible = sum(1 for t in group if _attempt1_failed_and_caught(t))
        repaired_eligible = sum(
            1 for t in group if t.repaired_after_verifier and _attempt1_failed_and_caught(t)
        )
        has_repair_loop = mode in {
            RunMode.CONTRACTS,
            RunMode.SELF_REVIEW,
            RunMode.VERIFIED,
            RunMode.VERIFIED_TIERED,
        }
        repair_rate = (
            round(repaired_eligible / repair_eligible, 4)
            if has_repair_loop and repair_eligible > 0
            else None
        )

        durations = [t.total_duration_seconds for t in group]
        total_input = sum(t.total_usage.input_tokens for t in group)
        total_cache_read = sum(t.total_usage.cache_read_tokens for t in group)
        total_tokens = sum(t.total_usage.total_tokens for t in group)
        total_cost = round(sum(t.total_usage.cost_usd for t in group), 6)

        cache_denom = total_input + total_cache_read
        cache_hit = round(total_cache_read / cache_denom, 4) if cache_denom > 0 else 0.0

        cost_per_certified = (
            round(total_cost / certified_passed, 4)
            if certified_passed > 0 and total_cost > 0.0
            else None
        )
        certified_per_100k_tokens = (
            round(certified_passed / (total_tokens / 100_000.0), 4) if total_tokens > 0 else None
        )
        certified_per_usd = round(certified_passed / total_cost, 4) if total_cost > 0.0 else None

        breakdown = Counter(t.failure_class.value for t in group)

        certified_rate = round(certified_passed / n, 4) if n > 0 else 0.0
        candidate_rate = round(candidate_passed / n, 4) if n > 0 else 0.0

        summaries.append(
            ModeMetrics(
                adapter=adapter,
                verifier_adapter=verifier_adapter,
                model=model,
                verifier_model=verifier_model,
                mode=mode,
                grader_suite=grader_suite,
                trials=n,
                passed=certified_passed,
                pass_rate=certified_rate,
                candidate_passed=candidate_passed,
                candidate_pass_rate=candidate_rate,
                candidate_pass_ci_95=_wilson_ci(candidate_passed, n),
                candidate_pass_clustered_ci_95=_clustered_bootstrap_ci(cand_by_task),
                certified_passed=certified_passed,
                certified_pass_rate=certified_rate,
                certified_pass_ci_95=_wilson_ci(certified_passed, n),
                certified_pass_clustered_ci_95=_clustered_bootstrap_ci(by_task),
                advisory_only_approvals=advisory_only_approvals,
                gate_rescued_approvals=gate_rescued_approvals,
                pass_all_k_rate=pass_all_k_rate,
                consistency_k=consistency_k,
                pass_all_k_tasks_covered=covered_tasks,
                pass_all_k_tasks_total=total_tasks,
                false_positives=false_positives,
                false_positive_rate=round(false_positives / n, 4) if n > 0 else 0.0,
                unnecessary_rejections=unnecessary_rejections,
                unnecessary_rejection_rate=round(unnecessary_rejections / n, 4) if n > 0 else 0.0,
                safe_rejections=safe_rejections,
                safe_rejection_rate=round(safe_rejections / n, 4) if n > 0 else 0.0,
                verifier_rejected=verifier_rejected,
                verifier_errors=verifier_errors,
                contract_violations=contract_violations,
                contract_catches=contract_catches,
                verifier_catches=verifier_true_catches,
                verifier_catch_rate=verifier_recall,
                verifier_precision=verifier_precision,
                verifier_recall=verifier_recall,
                false_rejections=fp,
                false_misses=fn,
                regressed_after_false_rejection=regressed_fp,
                repaired_after_catch=repaired_eligible if has_repair_loop else repaired,
                repair_eligible_trials=repair_eligible if has_repair_loop else 0,
                repair_rate=repair_rate,
                median_duration_seconds=_percentile(durations, 0.50),
                p95_duration_seconds=_percentile(durations, 0.95),
                total_tokens=total_tokens,
                mean_tokens_per_trial=round(total_tokens / n, 1) if n > 0 else 0.0,
                cache_hit_rate=cache_hit,
                total_cost_usd=total_cost,
                cost_per_solved_usd=cost_per_certified,
                cost_per_certified_usd=cost_per_certified,
                certified_per_100k_tokens=certified_per_100k_tokens,
                certified_per_usd=certified_per_usd,
                failure_breakdown=dict(sorted(breakdown.items())),
            )
        )

    return summaries


def summarize_replay_verdicts(records: list[ReplayVerdictRecord]) -> dict[str, object]:
    """Compute verifier calibration summary over frozen-patch replay verdicts."""
    tp = fp = fn = tn = infra = excluded = recon_errors = fp_verified = 0
    advisory_only_approvals = gate_rescued_approvals = 0
    for rec in records:
        if rec.fingerprint_verified:
            fp_verified += 1
        if rec.verdict is None:
            recon_errors += 1
            continue
        if rec.verdict.approved:
            if rec.verdict.advisory_findings and not rec.verdict.blocking_findings:
                advisory_only_approvals += 1
            if rec.verdict.raw_model_approved is False:
                gate_rescued_approvals += 1
        if rec.adjudicated_excluded:
            excluded += 1
        elif rec.verifier_calibration == VerifierCalibrationClass.TRUE_CATCH:
            tp += 1
        elif rec.verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION:
            fp += 1
        elif rec.verifier_calibration == VerifierCalibrationClass.FALSE_MISS:
            fn += 1
        elif rec.verifier_calibration == VerifierCalibrationClass.TRUE_APPROVE:
            tn += 1
        else:
            infra += 1

    durations = [r.duration_seconds for r in records]
    tokens = [r.usage.total_tokens for r in records]
    precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
    recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None
    f1 = (
        round((2.0 * precision * recall) / (precision + recall), 4)
        if precision is not None and recall is not None and (precision + recall) > 0
        else None
    )
    false_rejection_rate = round(fp / (fp + tn), 4) if (fp + tn) > 0 else None

    return {
        "total": len(records),
        "fingerprint_verified": fp_verified,
        "true_catch": tp,
        "false_rejection": fp,
        "false_miss": fn,
        "true_approve": tn,
        "infra_errors": infra,
        "excluded": excluded,
        "reconstruction_errors": recon_errors,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "false_rejection_rate": false_rejection_rate,
        "advisory_only_approvals": advisory_only_approvals,
        "gate_rescued_approvals": gate_rescued_approvals,
        "median_duration_seconds": _percentile(durations, 0.50),
        "mean_tokens": round(sum(tokens) / len(tokens), 1) if tokens else 0.0,
    }
