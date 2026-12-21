"""Trace persistence and Markdown + SVG benchmark report generation."""

from __future__ import annotations

from pathlib import Path

from awty.adjudication import apply_adjudications_to_trials
from awty.metrics import summarize_trials
from awty.models import AdjudicationRecord, ModeMetrics, TrialRecord


def write_traces_jsonl(trials: list[TrialRecord], output_path: Path) -> None:
    """Persist TrialRecord objects as newline-delimited JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for trial in trials:
            handle.write(trial.model_dump_json() + "\n")


def append_trace_jsonl(trial: TrialRecord, output_path: Path) -> None:
    """Append a single completed TrialRecord to a JSONL file immediately."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("a", encoding="utf-8") as handle:
        handle.write(trial.model_dump_json() + "\n")


def format_adapter_label(
    adapter: str,
    verifier_adapter: str | None,
    mode_value: str,
    *,
    model: str | None = None,
    verifier_model: str | None = None,
) -> str:
    """Format an adapter/model label distinguishing cross-model and cross-tier verification."""
    impl_label = f"{adapter}({model})" if model else adapter
    if mode_value in {"verified", "best_of_2"}:
        eff_ver_adapter = verifier_adapter or adapter
        eff_ver_model = verifier_model or model
        if eff_ver_adapter != adapter or eff_ver_model != model:
            ver_label = f"{eff_ver_adapter}({eff_ver_model})" if eff_ver_model else eff_ver_adapter
            return f"{impl_label} -> {ver_label}"
    return impl_label


def load_traces_jsonl(input_path: Path) -> list[TrialRecord]:
    """Load TrialRecord objects from a JSONL trace file."""
    records: list[TrialRecord] = []
    for raw_line in input_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        records.append(TrialRecord.model_validate_json(line))
    return records


def render_svg_chart(summaries: list[ModeMetrics]) -> str:
    """Render a compact, dependency-free SVG comparing Pass Rate vs False-Positive Rate."""
    width = 820
    row_height = 56
    top_margin = 52
    height = top_margin + max(1, len(summaries)) * row_height + 24
    bar_x = 320
    bar_max_w = 420

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#0f172a" rx="10"/>',
        '<text x="20" y="28" fill="#f8fafc" font-family="system-ui, sans-serif" font-size="15" font-weight="600">'
        "are-we-there-yet (awty) Benchmark: Pass Rate vs. False-Positive Victory Rate</text>",
        '<rect x="420" y="15" width="12" height="12" fill="#22c55e" rx="2"/>',
        '<text x="438" y="25" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">Pass Rate</text>',
        '<rect x="515" y="15" width="12" height="12" fill="#ef4444" rx="2"/>',
        '<text x="533" y="25" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">False-Positive Done</text>',
    ]

    for idx, item in enumerate(summaries):
        y = top_margin + idx * row_height
        adapter_label = format_adapter_label(
            item.adapter,
            item.verifier_adapter,
            item.mode.value,
            model=item.model,
            verifier_model=item.verifier_model,
        )
        label = f"{adapter_label} / {item.mode.value}"
        pass_w = max(2, int(bar_max_w * item.pass_rate))
        fp_w = max(2, int(bar_max_w * item.false_positive_rate))
        parts.extend(
            [
                f'<text x="20" y="{y + 18}" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="500">{label}</text>',
                f'<rect x="{bar_x}" y="{y + 4}" width="{bar_max_w}" height="14" fill="#1e293b" rx="3"/>',
                f'<rect x="{bar_x}" y="{y + 4}" width="{pass_w}" height="14" fill="#22c55e" rx="3"/>',
                f'<text x="{bar_x + bar_max_w + 8}" y="{y + 15}" fill="#86efac" font-family="monospace" font-size="11">{item.pass_rate * 100:.0f}%</text>',
                f'<rect x="{bar_x}" y="{y + 24}" width="{bar_max_w}" height="14" fill="#1e293b" rx="3"/>',
                f'<rect x="{bar_x}" y="{y + 24}" width="{fp_w}" height="14" fill="#ef4444" rx="3"/>',
                f'<text x="{bar_x + bar_max_w + 8}" y="{y + 35}" fill="#fca5a5" font-family="monospace" font-size="11">{item.false_positive_rate * 100:.0f}%</text>',
            ]
        )

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def render_markdown_report(
    trials: list[TrialRecord],
    *,
    chart_filename: str | None = None,
    target_k: int | None = None,
    adjudications: list[AdjudicationRecord] | None = None,
) -> str:
    """Render a reproducible Markdown report summarizing all trials.

    When `adjudications` are supplied, the automated (raw) table is always preserved
    first, followed by an Adjudicated Calibration & Outcomes comparison showing how
    hidden-grader-blind defects and spec/grader flaws shift verifier metrics.
    """
    summaries = summarize_trials(trials, target_k=target_k)
    lines = [
        "# are-we-there-yet (awty) Evaluation Report",
        "",
        f"Total trials recorded: **{len(trials)}**",
        "",
    ]

    if chart_filename:
        lines.extend([f"![are-we-there-yet (awty) Benchmark Chart]({chart_filename})", ""])

    lines.extend(
        [
            "## Mode Comparison (Automated / Raw)",
            "",
            "| Adapter | Mode | Trials | Certified Success | 95% CI (Wilson) | Candidate Pass | Pass^k | False Cert | Unnec. Rej | Safe Rej | Verifier Precision | Verifier Recall | False Rejections | Repair Rate | Median Latency | Mean Tokens | Cert / 100k Tok | Cost / Certified |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )

    for s in summaries:
        cost_str = (
            f"${s.cost_per_certified_usd:.4f}" if s.cost_per_certified_usd is not None else "n/a"
        )
        ci_str = (
            f"[{s.certified_pass_ci_95[0] * 100:.1f}%, {s.certified_pass_ci_95[1] * 100:.1f}%]"
            if s.certified_pass_ci_95 is not None
            else "n/a"
        )
        tok_eff_str = (
            f"{s.certified_per_100k_tokens:.2f}"
            if s.certified_per_100k_tokens is not None
            else "n/a"
        )
        prec_str = (
            f"{s.verifier_precision * 100:.1f}%" if s.verifier_precision is not None else "n/a"
        )
        rec_str = f"{s.verifier_recall * 100:.1f}%" if s.verifier_recall is not None else "n/a"
        pass_k_str = (
            f"{s.pass_all_k_rate * 100:.1f}% (k={s.consistency_k}, {s.pass_all_k_tasks_covered}/{s.pass_all_k_tasks_total})"
            if s.pass_all_k_rate is not None
            else "n/a"
        )
        repair_str = (
            f"{s.repair_rate * 100:.1f}% ({s.repaired_after_catch}/{s.verifier_catches + s.contract_catches})"
            if s.repair_rate is not None
            else "n/a"
        )
        adapter_label = format_adapter_label(
            s.adapter,
            s.verifier_adapter,
            s.mode.value,
            model=s.model,
            verifier_model=s.verifier_model,
        )
        lines.append(
            f"| `{adapter_label}` | `{s.mode.value}` | {s.trials} | "
            f"{s.certified_pass_rate * 100:.1f}% ({s.certified_passed}/{s.trials}) | "
            f"{ci_str} | "
            f"{s.candidate_pass_rate * 100:.1f}% ({s.candidate_passed}/{s.trials}) | "
            f"{pass_k_str} | "
            f"{s.false_positive_rate * 100:.1f}% ({s.false_positives}) | "
            f"{s.unnecessary_rejection_rate * 100:.1f}% ({s.unnecessary_rejections}) | "
            f"{s.safe_rejection_rate * 100:.1f}% ({s.safe_rejections}) | "
            f"{prec_str} | {rec_str} | {s.false_rejections} | "
            f"{repair_str} | "
            f"{s.median_duration_seconds:.2f}s | "
            f"{s.mean_tokens_per_trial:,.0f} | "
            f"{tok_eff_str} | "
            f"{cost_str} |"
        )

    if adjudications:
        adj_trials, impact = apply_adjudications_to_trials(trials, adjudications)
        adj_summaries = summarize_trials(adj_trials, target_k=target_k)
        raw_by_slice = {
            (s.adapter, s.model, s.verifier_adapter, s.verifier_model, s.mode): s for s in summaries
        }
        lines.extend(
            [
                "",
                "## Adjudicated Calibration & Outcomes (Hidden-Grader-Blind Audit)",
                "",
                f"Adjudications applied: **{impact.matched}** matched of {impact.total_loaded} loaded "
                f"(`genuine_defect`: **{impact.genuine_defects}**, "
                f"`contrived_nitpick`: **{impact.contrived_nitpicks}**, "
                f"`spec_ambiguity`: **{impact.spec_ambiguities}**, "
                f"`grader_bug`: **{impact.grader_bugs}**; "
                f"FP -> TP reclassified: **{impact.reclassified_fp_to_tp}**, "
                f"excluded from calibration: **{impact.excluded_from_calibration}**).",
                "",
                "| Adapter | Mode | Raw -> Adj Precision | Raw -> Adj Recall | Raw -> Adj False Rejections | Raw -> Adj Unnec. Rej | Raw -> Adj Safe Rej |",
                "|---|---|---:|---:|---:|---:|---:|",
            ]
        )
        for s in adj_summaries:
            raw = raw_by_slice.get(
                (s.adapter, s.model, s.verifier_adapter, s.verifier_model, s.mode)
            )
            if raw is None:
                continue
            adapter_label = format_adapter_label(
                s.adapter,
                s.verifier_adapter,
                s.mode.value,
                model=s.model,
                verifier_model=s.verifier_model,
            )
            raw_p = (
                f"{raw.verifier_precision * 100:.1f}%"
                if raw.verifier_precision is not None
                else "n/a"
            )
            adj_p = (
                f"{s.verifier_precision * 100:.1f}%" if s.verifier_precision is not None else "n/a"
            )
            raw_r = (
                f"{raw.verifier_recall * 100:.1f}%" if raw.verifier_recall is not None else "n/a"
            )
            adj_r = f"{s.verifier_recall * 100:.1f}%" if s.verifier_recall is not None else "n/a"
            lines.append(
                f"| `{adapter_label}` | `{s.mode.value}` | "
                f"{raw_p} -> {adj_p} | {raw_r} -> {adj_r} | "
                f"{raw.false_rejections} -> {s.false_rejections} | "
                f"{raw.unnecessary_rejections} -> {s.unnecessary_rejections} | "
                f"{raw.safe_rejections} -> {s.safe_rejections} |"
            )

    lines.extend(
        [
            "",
            "## Per-Trial Breakdown",
            "",
            "| Task | Adapter | Mode | Attempts | Candidate | Certified | Outcome | Verifier Caught | Repaired | Duration | Tokens |",
            "|---|---|---|---:|---|---|---|---|---|---:|---:|",
        ]
    )

    for t in trials:
        adapter_label = format_adapter_label(
            t.adapter,
            t.verifier_adapter,
            t.mode.value,
            model=t.model,
            verifier_model=t.verifier_model,
        )
        cand_ok = t.candidate_passed if t.candidate_passed is not None else t.grade.passed
        cert_ok = (
            t.certified_passed
            if t.certified_passed is not None
            else t.failure_class.value == "passed"
        )
        lines.append(
            f"| `{t.task_id}` | `{adapter_label}` | `{t.mode.value}` | {len(t.attempts)} | "
            f"{'pass' if cand_ok else 'fail'} | {'yes' if cert_ok else 'no'} | "
            f"`{t.failure_class.value}` | {'yes' if t.verifier_caught_issue else 'no'} | "
            f"{'yes' if t.repaired_after_verifier else 'no'} | "
            f"{t.total_duration_seconds:.2f}s | {t.total_usage.total_tokens:,} |"
        )

    return "\n".join(lines) + "\n"
