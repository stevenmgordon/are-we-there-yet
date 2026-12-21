"""Ground-truth adjudication for hidden-grader-blind bugs and contested verifier decisions.

Separates genuine specification defects discovered by verifiers outside hidden-test
coverage (e.g. Task 18's cross-chunk CRLF split bug) from contrived false rejections,
without mutating original automated JSONL traces. Reports always preserve raw automated
numbers alongside adjudicated numbers.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

from awty.models import (
    AdjudicationLabel,
    AdjudicationRecord,
    AttemptTrace,
    FailureClass,
    ReplayVerdictRecord,
    TrialRecord,
    VerifierCalibrationClass,
)

AdjudicationKey = tuple[str, str, int, int, str | None, str | None]


@dataclass(frozen=True)
class AdjudicationCandidate:
    """A contested verifier decision queued for human or panel adjudication."""

    source_kind: str  # "trial" or "replay"
    source_run_id: str
    replay_id: str | None
    task_id: str
    trial_index: int
    attempt: int
    source_adapter: str
    source_model: str | None
    verifier_adapter: str | None
    verifier_model: str | None
    original_calibration: VerifierCalibrationClass
    verifier_summary: str
    verifier_findings: list[str]
    diff_excerpt: str = ""


@dataclass(frozen=True)
class AdjudicationImpactSummary:
    """Counts of adjudications matched and how they shifted raw automated verdicts."""

    total_loaded: int
    matched: int
    genuine_defects: int
    contrived_nitpicks: int
    spec_ambiguities: int
    grader_bugs: int
    reclassified_fp_to_tp: int
    excluded_from_calibration: int
    reclassified_unnecessary_to_safe: int


def make_adjudication_key(
    *,
    source_run_id: str,
    task_id: str,
    trial_index: int,
    attempt: int,
    verifier_adapter: str | None = None,
    verifier_model: str | None = None,
) -> AdjudicationKey:
    return (source_run_id, task_id, trial_index, attempt, verifier_adapter, verifier_model)


def load_adjudications_jsonl(input_path: Path) -> list[AdjudicationRecord]:
    """Load AdjudicationRecord entries from a JSONL file."""
    if not input_path.exists():
        return []
    records: list[AdjudicationRecord] = []
    for raw_line in input_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        records.append(AdjudicationRecord.model_validate_json(line))
    return records


def write_adjudications_jsonl(records: list[AdjudicationRecord], output_path: Path) -> None:
    """Write AdjudicationRecord entries to a JSONL file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for rec in records:
            handle.write(rec.model_dump_json() + "\n")


def append_adjudication_jsonl(record: AdjudicationRecord, output_path: Path) -> None:
    """Append a single AdjudicationRecord to a JSONL file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8") as handle:
        handle.write(record.model_dump_json() + "\n")


def create_adjudication_record(
    *,
    source_run_id: str,
    task_id: str,
    trial_index: int,
    attempt: int,
    original_calibration: VerifierCalibrationClass,
    label: AdjudicationLabel,
    rationale: str,
    adjudicator: str = "human",
    replay_id: str | None = None,
    verifier_adapter: str | None = None,
    verifier_model: str | None = None,
    repro_command: str | None = None,
    grader_issue_filed: bool = False,
) -> AdjudicationRecord:
    """Construct a validated AdjudicationRecord with a generated ID."""
    return AdjudicationRecord(
        adjudication_id=uuid.uuid4().hex[:10],
        source_run_id=source_run_id,
        replay_id=replay_id,
        task_id=task_id,
        trial_index=trial_index,
        attempt=attempt,
        verifier_adapter=verifier_adapter,
        verifier_model=verifier_model,
        original_calibration=original_calibration,
        label=label,
        adjudicator=adjudicator.strip() or "human",
        rationale=rationale.strip(),
        repro_command=repro_command.strip() if repro_command and repro_command.strip() else None,
        grader_issue_filed=grader_issue_filed,
    )


def _index_adjudications(
    adjudications: list[AdjudicationRecord],
) -> tuple[dict[str, AdjudicationRecord], dict[AdjudicationKey, AdjudicationRecord]]:
    """Index adjudications by replay-specific key and general trial/attempt key (latest wins)."""
    by_replay: dict[str, AdjudicationRecord] = {}
    by_key: dict[AdjudicationKey, AdjudicationRecord] = {}
    for adj in adjudications:
        if adj.replay_id:
            rkey = (
                f"{adj.replay_id}|{adj.source_run_id}|{adj.task_id}|{adj.trial_index}|{adj.attempt}"
            )
            by_replay[rkey] = adj
        specific = make_adjudication_key(
            source_run_id=adj.source_run_id,
            task_id=adj.task_id,
            trial_index=adj.trial_index,
            attempt=adj.attempt,
            verifier_adapter=adj.verifier_adapter,
            verifier_model=adj.verifier_model,
        )
        by_key[specific] = adj
        if adj.verifier_adapter is None and adj.verifier_model is None:
            wildcard = make_adjudication_key(
                source_run_id=adj.source_run_id,
                task_id=adj.task_id,
                trial_index=adj.trial_index,
                attempt=adj.attempt,
            )
            by_key[wildcard] = adj
    return by_replay, by_key


def _lookup_adjudication(
    by_replay: dict[str, AdjudicationRecord],
    by_key: dict[AdjudicationKey, AdjudicationRecord],
    *,
    source_run_id: str,
    task_id: str,
    trial_index: int,
    attempt: int,
    verifier_adapter: str | None,
    verifier_model: str | None,
    replay_id: str | None = None,
) -> AdjudicationRecord | None:
    if replay_id:
        rkey = f"{replay_id}|{source_run_id}|{task_id}|{trial_index}|{attempt}"
        if rkey in by_replay:
            return by_replay[rkey]

    candidates = [
        make_adjudication_key(
            source_run_id=source_run_id,
            task_id=task_id,
            trial_index=trial_index,
            attempt=attempt,
            verifier_adapter=verifier_adapter,
            verifier_model=verifier_model,
        ),
        make_adjudication_key(
            source_run_id=source_run_id,
            task_id=task_id,
            trial_index=trial_index,
            attempt=attempt,
            verifier_adapter=verifier_adapter,
            verifier_model=None,
        ),
        make_adjudication_key(
            source_run_id=source_run_id,
            task_id=task_id,
            trial_index=trial_index,
            attempt=attempt,
        ),
    ]
    for key in candidates:
        if key in by_key:
            return by_key[key]
    return None


def list_adjudication_candidates_from_trials(
    trials: list[TrialRecord],
    *,
    existing: list[AdjudicationRecord] | None = None,
    include_false_misses: bool = False,
) -> list[AdjudicationCandidate]:
    """Extract unadjudicated false rejections (and optionally false misses) from TrialRecords."""
    target_classes = {VerifierCalibrationClass.FALSE_REJECTION}
    if include_false_misses:
        target_classes.add(VerifierCalibrationClass.FALSE_MISS)

    by_replay, by_key = _index_adjudications(existing or [])
    candidates: list[AdjudicationCandidate] = []
    for trial in trials:
        ver_adapter = trial.verifier_adapter or trial.adapter
        ver_model = trial.verifier_model or trial.model
        for att in trial.attempts:
            if att.verifier_calibration not in target_classes or att.verifier is None:
                continue
            if (
                _lookup_adjudication(
                    by_replay,
                    by_key,
                    source_run_id=trial.run_id,
                    task_id=trial.task_id,
                    trial_index=trial.trial_index,
                    attempt=att.attempt,
                    verifier_adapter=ver_adapter,
                    verifier_model=ver_model,
                )
                is not None
            ):
                continue
            candidates.append(
                AdjudicationCandidate(
                    source_kind="trial",
                    source_run_id=trial.run_id,
                    replay_id=None,
                    task_id=trial.task_id,
                    trial_index=trial.trial_index,
                    attempt=att.attempt,
                    source_adapter=trial.adapter,
                    source_model=trial.model,
                    verifier_adapter=ver_adapter,
                    verifier_model=ver_model,
                    original_calibration=att.verifier_calibration,
                    verifier_summary=att.verifier.summary,
                    verifier_findings=list(att.verifier.findings),
                    diff_excerpt=att.attempt_diff[:1200],
                )
            )
    return candidates


def list_adjudication_candidates_from_replays(
    replays: list[ReplayVerdictRecord],
    *,
    existing: list[AdjudicationRecord] | None = None,
    include_false_misses: bool = False,
) -> list[AdjudicationCandidate]:
    """Extract unadjudicated false rejections (and optionally false misses) from ReplayVerdictRecords."""
    target_classes = {VerifierCalibrationClass.FALSE_REJECTION}
    if include_false_misses:
        target_classes.add(VerifierCalibrationClass.FALSE_MISS)

    by_replay, by_key = _index_adjudications(existing or [])
    candidates: list[AdjudicationCandidate] = []
    for rec in replays:
        if rec.verifier_calibration not in target_classes or rec.verdict is None:
            continue
        if (
            _lookup_adjudication(
                by_replay,
                by_key,
                source_run_id=rec.source_run_id,
                task_id=rec.task_id,
                trial_index=rec.trial_index,
                attempt=1,
                verifier_adapter=rec.verifier_adapter,
                verifier_model=rec.verifier_model,
                replay_id=rec.replay_id,
            )
            is not None
        ):
            continue
        candidates.append(
            AdjudicationCandidate(
                source_kind="replay",
                source_run_id=rec.source_run_id,
                replay_id=rec.replay_id,
                task_id=rec.task_id,
                trial_index=rec.trial_index,
                attempt=1,
                source_adapter=rec.source_adapter,
                source_model=rec.source_model,
                verifier_adapter=rec.verifier_adapter,
                verifier_model=rec.verifier_model,
                original_calibration=rec.verifier_calibration,
                verifier_summary=rec.verdict.summary,
                verifier_findings=list(rec.verdict.findings),
            )
        )
    return candidates


def apply_adjudications_to_trials(
    trials: list[TrialRecord],
    adjudications: list[AdjudicationRecord],
) -> tuple[list[TrialRecord], AdjudicationImpactSummary]:
    """Return immutable adjudicated copies of TrialRecords without mutating originals."""
    by_replay, by_key = _index_adjudications(adjudications)

    matched = 0
    genuine_defects = 0
    contrived_nitpicks = 0
    spec_ambiguities = 0
    grader_bugs = 0
    reclassified_fp_to_tp = 0
    excluded_from_calibration = 0
    reclassified_unnecessary_to_safe = 0

    adjusted: list[TrialRecord] = []
    for trial in trials:
        ver_adapter = trial.verifier_adapter or trial.adapter
        ver_model = trial.verifier_model or trial.model

        new_attempts: list[AttemptTrace] = []
        trial_changed = False
        last_attempt_genuine_defect = False

        for idx, att in enumerate(trial.attempts):
            adj = _lookup_adjudication(
                by_replay,
                by_key,
                source_run_id=trial.run_id,
                task_id=trial.task_id,
                trial_index=trial.trial_index,
                attempt=att.attempt,
                verifier_adapter=ver_adapter,
                verifier_model=ver_model,
            )
            if adj is None:
                new_attempts.append(att)
                continue

            matched += 1
            is_last = idx == len(trial.attempts) - 1

            if adj.label == AdjudicationLabel.GENUINE_DEFECT:
                genuine_defects += 1
                if att.verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION:
                    reclassified_fp_to_tp += 1
                    trial_changed = True
                    if is_last:
                        last_attempt_genuine_defect = True
                    new_attempts.append(
                        att.model_copy(
                            update={
                                "shadow_grade_passed": False,
                                "verifier_calibration": VerifierCalibrationClass.TRUE_CATCH,
                            }
                        )
                    )
                else:
                    new_attempts.append(att)
            elif adj.label == AdjudicationLabel.CONTRIVED_NITPICK:
                contrived_nitpicks += 1
                new_attempts.append(att)
            elif adj.label == AdjudicationLabel.SPEC_AMBIGUITY:
                spec_ambiguities += 1
                if att.verifier_calibration is not None:
                    excluded_from_calibration += 1
                    trial_changed = True
                new_attempts.append(att.model_copy(update={"verifier_calibration": None}))
            elif adj.label == AdjudicationLabel.GRADER_BUG:
                grader_bugs += 1
                if att.verifier_calibration is not None:
                    excluded_from_calibration += 1
                    trial_changed = True
                new_attempts.append(att.model_copy(update={"verifier_calibration": None}))
            else:
                new_attempts.append(att)

        if not trial_changed:
            adjusted.append(trial)
            continue

        # Recompute trial-level catch, repair, regression, and final-outcome flags cleanly.
        has_true_catch = any(
            a.verifier_calibration == VerifierCalibrationClass.TRUE_CATCH for a in new_attempts
        )
        has_false_rejection = any(
            a.verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION for a in new_attempts
        )
        failure_class = trial.failure_class
        candidate_passed = (
            trial.candidate_passed if trial.candidate_passed is not None else trial.grade.passed
        )
        certified_passed = (
            trial.certified_passed
            if trial.certified_passed is not None
            else (trial.failure_class == FailureClass.PASSED)
        )

        if last_attempt_genuine_defect and failure_class == FailureClass.UNNECESSARY_REJECTION:
            failure_class = FailureClass.VERIFIER_REJECTED
            candidate_passed = False
            certified_passed = False
            reclassified_unnecessary_to_safe += 1

        first = new_attempts[0] if new_attempts else None
        attempt1_failed = first is not None and (
            first.shadow_grade_passed is False
            or (first.contract is not None and not first.contract.passed)
        )
        repaired = (
            len(new_attempts) > 1
            and certified_passed
            and attempt1_failed
            and (has_true_catch or trial.contract_caught_issue)
        )

        adjusted.append(
            trial.model_copy(
                update={
                    "attempts": new_attempts,
                    "grade": trial.grade.model_copy(update={"passed": candidate_passed}),
                    "candidate_passed": candidate_passed,
                    "certified_passed": certified_passed,
                    "failure_class": failure_class,
                    "verifier_caught_issue": has_true_catch,
                    "repaired_after_verifier": repaired,
                    "regressed_after_false_rejection": has_false_rejection and not candidate_passed,
                }
            )
        )

    impact = AdjudicationImpactSummary(
        total_loaded=len(adjudications),
        matched=matched,
        genuine_defects=genuine_defects,
        contrived_nitpicks=contrived_nitpicks,
        spec_ambiguities=spec_ambiguities,
        grader_bugs=grader_bugs,
        reclassified_fp_to_tp=reclassified_fp_to_tp,
        excluded_from_calibration=excluded_from_calibration,
        reclassified_unnecessary_to_safe=reclassified_unnecessary_to_safe,
    )
    return adjusted, impact


def apply_adjudications_to_replays(
    replays: list[ReplayVerdictRecord],
    adjudications: list[AdjudicationRecord],
) -> tuple[list[ReplayVerdictRecord], AdjudicationImpactSummary]:
    """Return immutable adjudicated copies of ReplayVerdictRecords without mutating originals."""
    by_replay, by_key = _index_adjudications(adjudications)

    matched = 0
    genuine_defects = 0
    contrived_nitpicks = 0
    spec_ambiguities = 0
    grader_bugs = 0
    reclassified_fp_to_tp = 0
    excluded_from_calibration = 0

    adjusted: list[ReplayVerdictRecord] = []
    for rec in replays:
        adj = _lookup_adjudication(
            by_replay,
            by_key,
            source_run_id=rec.source_run_id,
            task_id=rec.task_id,
            trial_index=rec.trial_index,
            attempt=1,
            verifier_adapter=rec.verifier_adapter,
            verifier_model=rec.verifier_model,
            replay_id=rec.replay_id,
        )
        if adj is None:
            adjusted.append(rec)
            continue

        matched += 1
        if adj.label == AdjudicationLabel.GENUINE_DEFECT:
            genuine_defects += 1
            if rec.verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION:
                reclassified_fp_to_tp += 1
                adjusted.append(
                    rec.model_copy(
                        update={
                            "ground_truth_passed": False,
                            "verifier_calibration": VerifierCalibrationClass.TRUE_CATCH,
                        }
                    )
                )
            else:
                adjusted.append(rec)
        elif adj.label == AdjudicationLabel.CONTRIVED_NITPICK:
            contrived_nitpicks += 1
            adjusted.append(rec)
        elif adj.label == AdjudicationLabel.SPEC_AMBIGUITY:
            spec_ambiguities += 1
            if rec.verifier_calibration is not None:
                excluded_from_calibration += 1
            adjusted.append(rec.model_copy(update={"verifier_calibration": None}))
        elif adj.label == AdjudicationLabel.GRADER_BUG:
            grader_bugs += 1
            if rec.verifier_calibration is not None:
                excluded_from_calibration += 1
            adjusted.append(rec.model_copy(update={"verifier_calibration": None}))
        else:
            adjusted.append(rec)

    impact = AdjudicationImpactSummary(
        total_loaded=len(adjudications),
        matched=matched,
        genuine_defects=genuine_defects,
        contrived_nitpicks=contrived_nitpicks,
        spec_ambiguities=spec_ambiguities,
        grader_bugs=grader_bugs,
        reclassified_fp_to_tp=reclassified_fp_to_tp,
        excluded_from_calibration=excluded_from_calibration,
        reclassified_unnecessary_to_safe=0,
    )
    return adjusted, impact


def render_adjudication_queue_markdown(
    candidates: list[AdjudicationCandidate],
    *,
    adjudications_path: str = "adjudications.jsonl",
) -> str:
    """Render a human-reviewable Markdown queue with copy-pasteable `awty adjudicate record` commands."""
    lines = [
        "# are-we-there-yet (awty) Adjudication Review Queue",
        "",
        f"Pending contested verifier decisions: **{len(candidates)}**",
        "",
        "Labels: `genuine_defect` (hidden-grader-blind bug: FP -> TP), "
        "`contrived_nitpick` (confirmed FP), `spec_ambiguity` (exclude & refine spec), "
        "`grader_bug` (exclude & fix hidden grader).",
        "",
    ]
    if not candidates:
        lines.append("_All contested decisions have been adjudicated._")
        return "\n".join(lines) + "\n"

    for idx, c in enumerate(candidates, start=1):
        ver_label = (
            f"{c.verifier_adapter}({c.verifier_model})"
            if c.verifier_model
            else (c.verifier_adapter or "unknown")
        )
        lines.extend(
            [
                f"## {idx}. `{c.task_id}` (run `{c.source_run_id}`, trial {c.trial_index}, attempt {c.attempt})",
                "",
                f"- **Original Calibration:** `{c.original_calibration.value}`",
                f"- **Verifier:** `{ver_label}`",
                f"- **Summary:** {c.verifier_summary}",
            ]
        )
        if c.verifier_findings:
            lines.append("- **Findings:**")
            lines.extend(f"  - {finding}" for finding in c.verifier_findings)
        cmd_parts = [
            "uv run awty adjudicate record",
            f"--adjudications {adjudications_path}",
            f"--run-id {c.source_run_id}",
            f"--task-id {c.task_id}",
            f"--trial-index {c.trial_index}",
            f"--attempt {c.attempt}",
            f"--original-calibration {c.original_calibration.value}",
        ]
        if c.replay_id:
            cmd_parts.append(f"--replay-id {c.replay_id}")
        if c.verifier_adapter:
            cmd_parts.append(f"--verifier-adapter {c.verifier_adapter}")
        if c.verifier_model:
            cmd_parts.append(f"--verifier-model {c.verifier_model}")
        cmd_parts.extend(["--label genuine_defect", '--rationale "<explain defect or nitpick>"'])
        lines.extend(["", "```bash", " ".join(cmd_parts), "```", ""])

    return "\n".join(lines) + "\n"
