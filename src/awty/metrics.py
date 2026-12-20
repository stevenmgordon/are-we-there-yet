"""Statistical aggregation for are-we-there-yet benchmark runs."""

from __future__ import annotations

import math
from collections import Counter, defaultdict

from awty.models import (
    FailureClass,
    ModeMetrics,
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
        contract_violations = sum(
            1 for t in group if t.failure_class == FailureClass.CONTRACT_VIOLATION
        )
        verifier_catches = sum(1 for t in group if t.verifier_caught_issue)
        repaired = sum(1 for t in group if t.repaired_after_verifier)
        regressed_fp = sum(1 for t in group if t.regressed_after_false_rejection)

        # pass^k consistency: fraction of distinct tasks that passed ALL recorded trials.
        by_task: dict[str, list[bool]] = defaultdict(list)
        for t in group:
            by_task[t.task_id].append(t.grade.passed)
        tasks_all_passed = sum(1 for outcomes in by_task.values() if all(outcomes))
        pass_all_k_rate = round(tasks_all_passed / len(by_task), 4) if by_task else 0.0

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

        durations = [t.total_duration_seconds for t in group]
        total_input = sum(t.total_usage.input_tokens for t in group)
        total_cache_read = sum(t.total_usage.cache_read_tokens for t in group)
        total_tokens = sum(t.total_usage.total_tokens for t in group)
        total_cost = round(sum(t.total_usage.cost_usd for t in group), 6)

        cache_denom = total_input + total_cache_read
        cache_hit = round(total_cache_read / cache_denom, 4) if cache_denom > 0 else 0.0

        imperfect_initial = sum(1 for t in group if t.verifier_caught_issue or not t.grade.passed)
        catch_rate = (
            round(verifier_catches / imperfect_initial, 4) if imperfect_initial > 0 else 0.0
        )
        repair_rate = round(repaired / verifier_catches, 4) if verifier_catches > 0 else 0.0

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
                false_positives=false_positives,
                false_positive_rate=round(false_positives / n, 4) if n > 0 else 0.0,
                contract_violations=contract_violations,
                verifier_catches=verifier_catches,
                verifier_catch_rate=catch_rate,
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
                cost_per_solved_usd=round(total_cost / passed, 4) if passed > 0 else None,
                failure_breakdown=dict(sorted(breakdown.items())),
            )
        )

    return summaries
