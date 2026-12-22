"""Patch-level ground-truth adjudication for hidden-grader-blind bugs and contested decisions.

Separates genuine specification defects discovered outside hidden-test coverage from
contrived nitpicks and spec ambiguities without mutating original automated traces.

Key design guarantees:
1. **Zero cross-run leakage:** Replay adjudications (`replay_id != None`) never leak onto
   live trials via `(source_run_id, task_id)`.
2. **Symmetric patch-level ground truth:** A `genuine_defect` on a patch (matched by
   `patch_fingerprint_hash` or shared `(source_run_id, task_id, trial_index, attempt)`)
   propagates to *every* verifier decision on that exact same patch—so approving a
   known-defective patch flips `TRUE_APPROVE -> FALSE_MISS`, and delivering it in
   baseline/self-review flips `PASSED -> FALSE_POSITIVE_DONE`.
3. **Clean exclusion for spec/grader flaws:** `spec_ambiguity` and `grader_bug` mark
   `adjudicated_excluded = True` and exclude the case from calibration and unnecessary-
   rejection counts without inflating `infra_errors`.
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
from awty.workspace import compute_fingerprint_digest

AdjudicationKey = tuple[str, str, int, int, str | None, str | None]
PatchSlotKey = tuple[str, str, int, int]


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
    patch_fingerprint_hash: str | None = None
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
    reclassified_tn_to_fn: int
    reclassified_passed_to_fp: int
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
    patch_fingerprint_hash: str | None = None,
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
        patch_fingerprint_hash=patch_fingerprint_hash,
        verifier_adapter=verifier_adapter,
        verifier_model=verifier_model,
        original_calibration=original_calibration,
        label=label,
        adjudicator=adjudicator.strip() or "human",
        rationale=rationale.strip(),
        repro_command=repro_command.strip() if repro_command and repro_command.strip() else None,
        grader_issue_filed=grader_issue_filed,
    )


def _attempt_patch_hash(att: AttemptTrace) -> str | None:
    if att.candidate_fingerprint:
        return compute_fingerprint_digest(att.candidate_fingerprint)
    return None


def _index_adjudications(
    adjudications: list[AdjudicationRecord],
) -> tuple[
    dict[str, AdjudicationRecord],
    dict[AdjudicationKey, AdjudicationRecord],
    dict[str, AdjudicationRecord],
    dict[PatchSlotKey, AdjudicationRecord],
]:
    """Index adjudications cleanly without cross-leaking replay labels into live trials.

    Returns:
    - `by_replay`: exact replay-verdict adjudications (`replay_id != None`)
    - `by_trial_key`: exact live-trial adjudications (`replay_id is None`)
    - `patch_defects_by_hash`: patch-level `GENUINE_DEFECT` map keyed by canonical patch SHA-256
    - `patch_defects_by_slot`: patch-level `GENUINE_DEFECT` map keyed by `(run_id, task_id, trial_index, attempt)`
      for shared frozen-patch replay propagation when two verifiers inspect the exact same candidate slot.
    """
    by_replay: dict[str, AdjudicationRecord] = {}
    by_trial_key: dict[AdjudicationKey, AdjudicationRecord] = {}
    patch_defects_by_hash: dict[str, AdjudicationRecord] = {}
    patch_defects_by_slot: dict[PatchSlotKey, AdjudicationRecord] = {}

    for adj in adjudications:
        if adj.replay_id:
            rkey = (
                f"{adj.replay_id}|{adj.source_run_id}|{adj.task_id}|{adj.trial_index}|{adj.attempt}"
            )
            by_replay[rkey] = adj
        else:
            specific = make_adjudication_key(
                source_run_id=adj.source_run_id,
                task_id=adj.task_id,
                trial_index=adj.trial_index,
                attempt=adj.attempt,
                verifier_adapter=adj.verifier_adapter,
                verifier_model=adj.verifier_model,
            )
            by_trial_key[specific] = adj
            if adj.verifier_adapter is None and adj.verifier_model is None:
                wildcard = make_adjudication_key(
                    source_run_id=adj.source_run_id,
                    task_id=adj.task_id,
                    trial_index=adj.trial_index,
                    attempt=adj.attempt,
                )
                by_trial_key[wildcard] = adj

        if adj.label == AdjudicationLabel.GENUINE_DEFECT:
            if adj.patch_fingerprint_hash:
                patch_defects_by_hash[adj.patch_fingerprint_hash] = adj
            slot: PatchSlotKey = (adj.source_run_id, adj.task_id, adj.trial_index, adj.attempt)
            patch_defects_by_slot[slot] = adj

    return by_replay, by_trial_key, patch_defects_by_hash, patch_defects_by_slot


def _lookup_trial_adjudication(
    by_trial_key: dict[AdjudicationKey, AdjudicationRecord],
    *,
    source_run_id: str,
    task_id: str,
    trial_index: int,
    attempt: int,
    verifier_adapter: str | None,
    verifier_model: str | None,
) -> AdjudicationRecord | None:
    """Look up a live-trial adjudication (strictly ignoring replay-only records)."""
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
        if key in by_trial_key:
            return by_trial_key[key]
    return None


def _lookup_replay_adjudication(
    by_replay: dict[str, AdjudicationRecord],
    *,
    replay_id: str,
    source_run_id: str,
    task_id: str,
    trial_index: int,
    attempt: int,
) -> AdjudicationRecord | None:
    rkey = f"{replay_id}|{source_run_id}|{task_id}|{trial_index}|{attempt}"
    return by_replay.get(rkey)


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

    _, by_trial_key, _, _ = _index_adjudications(existing or [])
    candidates: list[AdjudicationCandidate] = []
    for trial in trials:
        ver_adapter = trial.verifier_adapter or trial.adapter
        ver_model = trial.verifier_model or trial.model
        for att in trial.attempts:
            if att.verifier_calibration not in target_classes or att.verifier is None:
                continue
            if (
                _lookup_trial_adjudication(
                    by_trial_key,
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
                    patch_fingerprint_hash=_attempt_patch_hash(att),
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

    by_replay, _, _, _ = _index_adjudications(existing or [])
    candidates: list[AdjudicationCandidate] = []
    for rec in replays:
        if rec.verifier_calibration not in target_classes or rec.verdict is None:
            continue
        if (
            _lookup_replay_adjudication(
                by_replay,
                replay_id=rec.replay_id,
                source_run_id=rec.source_run_id,
                task_id=rec.task_id,
                trial_index=rec.trial_index,
                attempt=1,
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
                patch_fingerprint_hash=rec.patch_fingerprint_hash,
            )
        )
    return candidates


def apply_adjudications_to_trials(
    trials: list[TrialRecord],
    adjudications: list[AdjudicationRecord],
    *,
    propagate_patch_defects: bool = True,
) -> tuple[list[TrialRecord], AdjudicationImpactSummary]:
    """Return immutable adjudicated copies of TrialRecords without mutating originals.

    Strictly isolates live-trial adjudications from replay-only adjudications, while
    optionally propagating patch-level `GENUINE_DEFECT` judgments across all arms
    matching the same `patch_fingerprint_hash` (or shared patch slot).
    """
    _, by_trial_key, patch_defects_by_hash, patch_defects_by_slot = _index_adjudications(
        adjudications
    )

    matched = 0
    genuine_defects = 0
    contrived_nitpicks = 0
    spec_ambiguities = 0
    grader_bugs = 0
    reclassified_fp_to_tp = 0
    reclassified_tn_to_fn = 0
    reclassified_passed_to_fp = 0
    excluded_from_calibration = 0
    reclassified_unnecessary_to_safe = 0

    adjusted: list[TrialRecord] = []
    for trial in trials:
        ver_adapter = trial.verifier_adapter or trial.adapter
        ver_model = trial.verifier_model or trial.model

        new_attempts: list[AttemptTrace] = []
        trial_changed = False
        last_attempt_genuine_defect = False
        last_attempt_excluded = False

        for idx, att in enumerate(trial.attempts):
            is_last = idx == len(trial.attempts) - 1
            adj = _lookup_trial_adjudication(
                by_trial_key,
                source_run_id=trial.run_id,
                task_id=trial.task_id,
                trial_index=trial.trial_index,
                attempt=att.attempt,
                verifier_adapter=ver_adapter,
                verifier_model=ver_model,
            )

            # Symmetric patch-level propagation: if this exact patch was adjudicated as
            # GENUINE_DEFECT (e.g. via replay or another arm), apply it symmetrically here.
            propagated_defect: AdjudicationRecord | None = None
            if adj is None and propagate_patch_defects:
                phash = _attempt_patch_hash(att)
                slot: PatchSlotKey = (trial.run_id, trial.task_id, trial.trial_index, att.attempt)
                if phash and phash in patch_defects_by_hash:
                    propagated_defect = patch_defects_by_hash[phash]
                elif slot in patch_defects_by_slot:
                    propagated_defect = patch_defects_by_slot[slot]

            if adj is None and propagated_defect is None:
                new_attempts.append(att)
                continue

            if adj is not None:
                matched += 1
                label = adj.label
            else:
                label = AdjudicationLabel.GENUINE_DEFECT

            if label == AdjudicationLabel.GENUINE_DEFECT:
                if adj is not None:
                    genuine_defects += 1
                if is_last:
                    last_attempt_genuine_defect = True
                if att.verifier_calibration == VerifierCalibrationClass.FALSE_REJECTION:
                    reclassified_fp_to_tp += 1
                    trial_changed = True
                    new_attempts.append(
                        att.model_copy(
                            update={
                                "shadow_grade_passed": False,
                                "verifier_calibration": VerifierCalibrationClass.TRUE_CATCH,
                            }
                        )
                    )
                elif att.verifier_calibration == VerifierCalibrationClass.TRUE_APPROVE:
                    reclassified_tn_to_fn += 1
                    trial_changed = True
                    new_attempts.append(
                        att.model_copy(
                            update={
                                "shadow_grade_passed": False,
                                "verifier_calibration": VerifierCalibrationClass.FALSE_MISS,
                            }
                        )
                    )
                else:
                    if is_last and trial.failure_class == FailureClass.PASSED:
                        trial_changed = True
                    new_attempts.append(
                        att.model_copy(update={"shadow_grade_passed": False})
                        if att.shadow_grade_passed is True
                        else att
                    )
            elif label == AdjudicationLabel.CONTRIVED_NITPICK:
                contrived_nitpicks += 1
                new_attempts.append(att)
            elif label in {AdjudicationLabel.SPEC_AMBIGUITY, AdjudicationLabel.GRADER_BUG}:
                if label == AdjudicationLabel.SPEC_AMBIGUITY:
                    spec_ambiguities += 1
                else:
                    grader_bugs += 1
                if att.verifier_calibration is not None:
                    excluded_from_calibration += 1
                trial_changed = True
                if is_last:
                    last_attempt_excluded = True
                new_attempts.append(att.model_copy(update={"verifier_calibration": None}))
            else:
                new_attempts.append(att)

        if not trial_changed:
            adjusted.append(trial)
            continue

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
        adjudicated_excluded = trial.adjudicated_excluded

        if last_attempt_excluded:
            adjudicated_excluded = True
        elif last_attempt_genuine_defect:
            if failure_class == FailureClass.UNNECESSARY_REJECTION:
                failure_class = FailureClass.VERIFIER_REJECTED
                candidate_passed = False
                certified_passed = False
                reclassified_unnecessary_to_safe += 1
            elif failure_class == FailureClass.PASSED:
                failure_class = FailureClass.FALSE_POSITIVE_DONE
                candidate_passed = False
                certified_passed = False
                reclassified_passed_to_fp += 1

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
                    "candidate_passed": candidate_passed,
                    "certified_passed": certified_passed,
                    "failure_class": failure_class,
                    "adjudicated_excluded": adjudicated_excluded,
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
        reclassified_tn_to_fn=reclassified_tn_to_fn,
        reclassified_passed_to_fp=reclassified_passed_to_fp,
        excluded_from_calibration=excluded_from_calibration,
        reclassified_unnecessary_to_safe=reclassified_unnecessary_to_safe,
    )
    return adjusted, impact


def apply_adjudications_to_replays(
    replays: list[ReplayVerdictRecord],
    adjudications: list[AdjudicationRecord],
    *,
    propagate_patch_defects: bool = True,
) -> tuple[list[ReplayVerdictRecord], AdjudicationImpactSummary]:
    """Return immutable adjudicated copies of ReplayVerdictRecords with shared patch-level truth.

    When Verifier B finds a `GENUINE_DEFECT` on frozen patch P and Verifier A approved patch P,
    `propagate_patch_defects=True` automatically flips Verifier A's `TRUE_APPROVE` to
    `FALSE_MISS` (`ground_truth_passed=False`) so recall is consistent across all reviewers
    of the exact same patch.
    """
    by_replay, _, patch_defects_by_hash, patch_defects_by_slot = _index_adjudications(adjudications)

    matched = 0
    genuine_defects = 0
    contrived_nitpicks = 0
    spec_ambiguities = 0
    grader_bugs = 0
    reclassified_fp_to_tp = 0
    reclassified_tn_to_fn = 0
    excluded_from_calibration = 0

    adjusted: list[ReplayVerdictRecord] = []
    for rec in replays:
        adj = _lookup_replay_adjudication(
            by_replay,
            replay_id=rec.replay_id,
            source_run_id=rec.source_run_id,
            task_id=rec.task_id,
            trial_index=rec.trial_index,
            attempt=1,
        )

        # Shared patch-level defect propagation across verifiers reviewing the exact same patch.
        propagated_defect: AdjudicationRecord | None = None
        if adj is None and propagate_patch_defects:
            slot: PatchSlotKey = (rec.source_run_id, rec.task_id, rec.trial_index, 1)
            if rec.patch_fingerprint_hash and rec.patch_fingerprint_hash in patch_defects_by_hash:
                propagated_defect = patch_defects_by_hash[rec.patch_fingerprint_hash]
            elif slot in patch_defects_by_slot:
                propagated_defect = patch_defects_by_slot[slot]

        if adj is None and propagated_defect is None:
            adjusted.append(rec)
            continue

        if adj is not None:
            matched += 1
            label = adj.label
        else:
            label = AdjudicationLabel.GENUINE_DEFECT

        if label == AdjudicationLabel.GENUINE_DEFECT:
            if adj is not None:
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
            elif rec.verifier_calibration == VerifierCalibrationClass.TRUE_APPROVE:
                reclassified_tn_to_fn += 1
                adjusted.append(
                    rec.model_copy(
                        update={
                            "ground_truth_passed": False,
                            "verifier_calibration": VerifierCalibrationClass.FALSE_MISS,
                        }
                    )
                )
            else:
                adjusted.append(rec)
        elif label == AdjudicationLabel.CONTRIVED_NITPICK:
            contrived_nitpicks += 1
            adjusted.append(rec)
        elif label in {AdjudicationLabel.SPEC_AMBIGUITY, AdjudicationLabel.GRADER_BUG}:
            if label == AdjudicationLabel.SPEC_AMBIGUITY:
                spec_ambiguities += 1
            else:
                grader_bugs += 1
            if rec.verifier_calibration is not None:
                excluded_from_calibration += 1
            adjusted.append(
                rec.model_copy(
                    update={
                        "verifier_calibration": None,
                        "adjudicated_excluded": True,
                    }
                )
            )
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
        reclassified_tn_to_fn=reclassified_tn_to_fn,
        reclassified_passed_to_fp=0,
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
        "Labels: `genuine_defect` (hidden-grader-blind bug: FP -> TP, propagates to all reviewers of the same patch), "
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
        if c.patch_fingerprint_hash:
            lines.append(f"- **Patch SHA-256:** `{c.patch_fingerprint_hash[:16]}`")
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
        if c.patch_fingerprint_hash:
            cmd_parts.append(f"--patch-hash {c.patch_fingerprint_hash}")
        if c.verifier_adapter:
            cmd_parts.append(f"--verifier-adapter {c.verifier_adapter}")
        if c.verifier_model:
            cmd_parts.append(f"--verifier-model {c.verifier_model}")
        cmd_parts.extend(["--label genuine_defect", '--rationale "<explain defect or nitpick>"'])
        lines.extend(["", "```bash", " ".join(cmd_parts), "```", ""])

    return "\n".join(lines) + "\n"
