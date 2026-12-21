"""Statistical aggregation for are-we-there-yet benchmark runs."""

from __future__ import annotations

import math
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


def summarize_trials(trials: list[TrialRecord]) -> list[ModeMetrics]:
    """Compute per-(adapter, model, verifier, mode) reliability, verifier calibration, and cost/latency metrics."""
    grouped: dict[tuple[str, str | None, str | None, str | None, RunMode], list[TrialRecord]] = (
        defaultdict(list)
    )
    for trial in trials:
        ver_name: str | None = None
        ver_model: str | None = None
        if trial.mode == RunMode.VERIFIED:
            ver_name = trial.verifier_adapter or trial.adapter
            ver_model = trial.verifier_model or trial.model
        grouped[(trial.adapter, trial.model, ver_name, ver_model, trial.mode)].append(trial)

    summaries: list[ModeMetrics] = []
    for (adapter, model, verifier_adapter, verifier_model, mode), group in sorted(
        grouped.items(),
        key=lambda kv: (kv[0][0], kv[0][1] or "", kv[0][2] or "", kv[0][3] or "", kv[0][4].value),
    ):
        n = len(group)
        passed = sum(1 for t in group if t.grade.passed)
        false_positives = sum(
            1 for t in group if t.failure_class == FailureClass.FALSE_POSITIVE_DONE
        )
        verifier_rejected = sum(
            1 for t in group if t.failure_class == FailureClass.VERIFIER_REJECTED
        )
        contract_violations = sum(
            1 for t in group if t.failure_class == FailureClass.CONTRACT_VIOLATION
        )
        contract_catches = sum(1 for t in group if t.contract_caught_issue)
        repaired = sum(1 for t in group if t.repaired_after_verifier)
        regressed_fp = sum(1 for t in group if t.regressed_after_false_rejection)

        # pass^k consistency: ONLY defined when tasks have >= 2 trials (evaluated at max common k).
        by_task: dict[str, list[bool]] = defaultdict(list)
        for t in group:
            by_task[t.task_id].append(t.grade.passed)
        max_k = max((len(v) for v in by_task.values()), default=0)
        if max_k >= 2:
            eligible = [outcomes[:max_k] for outcomes in by_task.values() if len(outcomes) >= max_k]
            tasks_all_passed = sum(1 for outcomes in eligible if all(outcomes))
            pass_all_k_rate: float | None = (
                round(tasks_all_passed / len(eligible), 4) if eligible else None
            )
            consistency_k: int | None = max_k
        else:
            pass_all_k_rate = None
            consistency_k = None

        # Verifier confusion matrix across all shadow-graded verifier decisions.
        tp = fp = fn = 0
        for t in group:
            for att in t.attempts:
                if att.verifier_calibration == VerifierCalibrationClass.TRUE_CATCH:
                    tp += 1
                elif att.verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION:
                    fp += 1
                elif att.verifier_calibration == VerifierCalibrationClass.FALSE_MISS:
                    fn += 1

        verifier_precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
        verifier_recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None

        # Uninflated catch count: true verifier catches only (never false rejections or contracts).
        verifier_true_catches = (
            tp if (tp + fp + fn) > 0 else sum(1 for t in group if t.verifier_caught_issue)
        )

        # Repair denominator: trials where Attempt 1 actually failed and was caught.
        caught_real_failures = sum(
            1 for t in group if t.verifier_caught_issue or t.contract_caught_issue
        )
        repair_rate = (
            round(repaired / caught_real_failures, 4) if caught_real_failures > 0 else None
        )

        durations = [t.total_duration_seconds for t in group]
        total_input = sum(t.total_usage.input_tokens for t in group)
        total_cache_read = sum(t.total_usage.cache_read_tokens for t in group)
        total_tokens = sum(t.total_usage.total_tokens for t in group)
        total_cost = round(sum(t.total_usage.cost_usd for t in group), 6)

        cache_denom = total_input + total_cache_read
        cache_hit = round(total_cache_read / cache_denom, 4) if cache_denom > 0 else 0.0

        cost_per_solved = round(total_cost / passed, 4) if passed > 0 and total_cost > 0.0 else None

        breakdown = Counter(t.failure_class.value for t in group)

        summaries.append(
            ModeMetrics(
                adapter=adapter,
                verifier_adapter=verifier_adapter,
                model=model,
                verifier_model=verifier_model,
                mode=mode,
                trials=n,
                passed=passed,
                pass_rate=round(passed / n, 4) if n > 0 else 0.0,
                pass_all_k_rate=pass_all_k_rate,
                consistency_k=consistency_k,
                false_positives=false_positives,
                false_positive_rate=round(false_positives / n, 4) if n > 0 else 0.0,
                verifier_rejected=verifier_rejected,
                contract_violations=contract_violations,
                contract_catches=contract_catches,
                verifier_catches=verifier_true_catches,
                verifier_catch_rate=verifier_recall,
                verifier_precision=verifier_precision,
                verifier_recall=verifier_recall,
                false_rejections=fp,
                false_misses=fn,
                regressed_after_false_rejection=regressed_fp,
                repaired_after_catch=repaired,
                repair_rate=repair_rate,
                median_duration_seconds=_percentile(durations, 0.50),
                p95_duration_seconds=_percentile(durations, 0.95),
                total_tokens=total_tokens,
                mean_tokens_per_trial=round(total_tokens / n, 1) if n > 0 else 0.0,
                cache_hit_rate=cache_hit,
                total_cost_usd=total_cost,
                cost_per_solved_usd=cost_per_solved,
                failure_breakdown=dict(sorted(breakdown.items())),
            )
        )

    return summaries


def summarize_replay_verdicts(records: list[ReplayVerdictRecord]) -> dict[str, object]:
    """Compute verifier calibration summary over frozen-patch replay verdicts."""
    tp = fp = fn = tn = infra = 0
    for rec in records:
        if rec.verifier_calibration == VerifierCalibrationClass.TRUE_CATCH:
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
    false_rejection_rate = round(fp / (fp + tn), 4) if (fp + tn) > 0 else None

    return {
        "total": len(records),
        "true_catch": tp,
        "false_rejection": fp,
        "false_miss": fn,
        "true_approve": tn,
        "infra_errors": infra,
        "precision": precision,
        "recall": recall,
        "false_rejection_rate": false_rejection_rate,
        "median_duration_seconds": _percentile(durations, 0.50),
        "mean_tokens": round(sum(tokens) / len(tokens), 1) if tokens else 0.0,
    }
