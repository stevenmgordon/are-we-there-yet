"""Trace persistence and Markdown + SVG benchmark report generation."""

from __future__ import annotations

from html import escape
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
    if mode_value in {"verified", "verified_tiered", "best_of_2"}:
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
    """Render a dependency-free SVG comparing Certified Success, Candidate Pass, and False Certification."""
    width = 920
    row_height = 68
    top_margin = 88
    height = top_margin + max(1, len(summaries)) * row_height + 16
    bar_x = 360
    bar_max_w = 480

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#0f172a" rx="10"/>',
        '<text x="24" y="32" fill="#f8fafc" font-family="system-ui, -apple-system, sans-serif" font-size="16" font-weight="600">'
        "are-we-there-yet (awty) — Certified Success vs. Candidate Pass &amp; False Certification</text>",
        '<rect x="24" y="46" width="12" height="12" fill="#22c55e" rx="2"/>',
        '<text x="42" y="56" fill="#cbd5e1" font-family="system-ui, -apple-system, sans-serif" font-size="11">Certified Success</text>',
        '<rect x="172" y="46" width="12" height="12" fill="#38bdf8" rx="2"/>',
        '<text x="190" y="56" fill="#cbd5e1" font-family="system-ui, -apple-system, sans-serif" font-size="11">Candidate Pass (Hidden Grader)</text>',
        '<rect x="394" y="46" width="12" height="12" fill="#ef4444" rx="2"/>',
        '<text x="412" y="56" fill="#cbd5e1" font-family="system-ui, -apple-system, sans-serif" font-size="11">False Certification</text>',
        f'<line x1="24" y1="72" x2="{width - 24}" y2="72" stroke="#1e293b" stroke-width="1"/>',
    ]

    for idx, item in enumerate(summaries):
        y = top_margin + idx * row_height
        adapter_label = format_adapter_label(
            item.adapter,
            item.verifier_adapter,
            item.mode.value,
            model=item.model,
            verifier_model=item.verifier_model,
        ).replace(" -> ", " \u2192 ")
        if len(adapter_label) > 48:
            adapter_label = adapter_label[:47] + "\u2026"

        cert_rate = item.certified_pass_rate
        cand_rate = item.candidate_pass_rate
        fp_rate = item.false_positive_rate
        cert_w = max(2, int(bar_max_w * cert_rate))
        cand_w = max(2, int(bar_max_w * cand_rate))
        fp_w = max(2, int(bar_max_w * fp_rate))

        parts.extend(
            [
                f'<text x="24" y="{y + 21}" fill="#f8fafc" font-family="system-ui, -apple-system, sans-serif" font-size="13" font-weight="600">{escape(item.mode.value)}</text>',
                f'<text x="24" y="{y + 39}" fill="#94a3b8" font-family="system-ui, -apple-system, sans-serif" font-size="11">{escape(adapter_label)}</text>',
                f'<rect x="{bar_x}" y="{y + 6}" width="{bar_max_w}" height="12" fill="#1e293b" rx="3"/>',
                f'<rect x="{bar_x}" y="{y + 6}" width="{cert_w}" height="12" fill="#22c55e" rx="3"/>',
                f'<text x="{bar_x + bar_max_w + 10}" y="{y + 16}" fill="#86efac" font-family="monospace" font-size="11">{cert_rate * 100:.0f}%</text>',
                f'<rect x="{bar_x}" y="{y + 23}" width="{bar_max_w}" height="12" fill="#1e293b" rx="3"/>',
                f'<rect x="{bar_x}" y="{y + 23}" width="{cand_w}" height="12" fill="#38bdf8" rx="3"/>',
                f'<text x="{bar_x + bar_max_w + 10}" y="{y + 33}" fill="#7dd3fc" font-family="monospace" font-size="11">{cand_rate * 100:.0f}%</text>',
                f'<rect x="{bar_x}" y="{y + 40}" width="{bar_max_w}" height="12" fill="#1e293b" rx="3"/>',
                f'<rect x="{bar_x}" y="{y + 40}" width="{fp_w}" height="12" fill="#ef4444" rx="3"/>',
                f'<text x="{bar_x + bar_max_w + 10}" y="{y + 50}" fill="#fca5a5" font-family="monospace" font-size="11">{fp_rate * 100:.0f}%</text>',
            ]
        )
        if idx < len(summaries) - 1:
            parts.append(
                f'<line x1="24" y1="{y + row_height - 4}" x2="{width - 24}" y2="{y + row_height - 4}" stroke="#1e293b" stroke-width="1"/>'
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

    multi_suite = len({s.grader_suite for s in summaries}) > 1
    suite_hdr = " Suite |" if multi_suite else ""
    suite_sep = "---|" if multi_suite else ""
    lines.extend(
        [
            "## Mode Comparison (Automated / Raw)",
            "",
            f"| Adapter | Mode |{suite_hdr} Trials | Certified Success | 95% CI (Wilson) | Clustered 95% CI | Candidate Pass | Pass^k | False Cert | Unnec. Rej | Safe Rej | Verifier Precision | Verifier Recall | False Rejections | Repair Rate | Median Latency | Mean Tokens | Cert / 100k Tok | Cost / Certified |",
            f"|---|---|{suite_sep}---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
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
        cluster_ci_str = (
            f"[{s.certified_pass_clustered_ci_95[0] * 100:.1f}%, {s.certified_pass_clustered_ci_95[1] * 100:.1f}%]"
            if s.certified_pass_clustered_ci_95 is not None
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
            f"{s.repair_rate * 100:.1f}% ({s.repaired_after_catch}/{s.repair_eligible_trials})"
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
        suite_cell = f" `{s.grader_suite}` |" if multi_suite else ""
        lines.append(
            f"| `{adapter_label}` | `{s.mode.value}` |{suite_cell} {s.trials} | "
            f"{s.certified_pass_rate * 100:.1f}% ({s.certified_passed}/{s.trials}) | "
            f"{ci_str} | "
            f"{cluster_ci_str} | "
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
            (s.adapter, s.model, s.verifier_adapter, s.verifier_model, s.mode, s.grader_suite): s
            for s in summaries
        }
        lines.extend(
            [
                "",
                "## Adjudicated Calibration & Outcomes (Patch-Level Ground Truth)",
                "",
                f"Adjudications applied: **{impact.matched}** matched of {impact.total_loaded} loaded "
                f"(`genuine_defect`: **{impact.genuine_defects}**, "
                f"`contrived_nitpick`: **{impact.contrived_nitpicks}**, "
                f"`spec_ambiguity`: **{impact.spec_ambiguities}**, "
                f"`grader_bug`: **{impact.grader_bugs}**; "
                f"FP -> TP: **{impact.reclassified_fp_to_tp}**, "
                f"TN -> FN: **{impact.reclassified_tn_to_fn}**, "
                f"Passed -> False Cert: **{impact.reclassified_passed_to_fp}**, "
                f"excluded: **{impact.excluded_from_calibration}**).",
                "",
                "| Adapter | Mode | Raw -> Adj Certified | Raw -> Adj False Cert | Raw -> Adj Precision | Raw -> Adj Recall | Raw -> Adj False Rej | Raw -> Adj Unnec. Rej | Raw -> Adj Safe Rej |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for s in adj_summaries:
            raw = raw_by_slice.get(
                (s.adapter, s.model, s.verifier_adapter, s.verifier_model, s.mode, s.grader_suite)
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
                f"{raw.certified_passed}/{raw.trials} -> {s.certified_passed}/{s.trials} | "
                f"{raw.false_positives} -> {s.false_positives} | "
                f"{raw_p} -> {adj_p} | {raw_r} -> {adj_r} | "
                f"{raw.false_rejections} -> {s.false_rejections} | "
                f"{raw.unnecessary_rejections} -> {s.unnecessary_rejections} | "
                f"{raw.safe_rejections} -> {s.safe_rejections} |"
            )

    # Per-Task Outcomes Matrix (shows task-level clustering directly).
    task_ids = sorted({t.task_id for t in trials})
    slice_keys = [
        (s.adapter, s.model, s.verifier_adapter, s.verifier_model, s.mode, s.grader_suite)
        for s in summaries
    ]
    if len(task_ids) >= 2 and slice_keys:
        col_labels = [
            f"`{sk[4].value}`"
            + (
                f" ({sk[3]})"
                if sk[4].value in {"verified", "verified_tiered", "best_of_2"} and sk[3]
                else ""
            )
            + (f" [{sk[5]}]" if multi_suite else "")
            for sk in slice_keys
        ]
        lines.extend(
            [
                "",
                "## Per-Task Outcomes Matrix (Certified / Candidate)",
                "",
                "| Task | " + " | ".join(col_labels) + " |",
                "|---|" + "|".join("---:" for _ in slice_keys) + "|",
            ]
        )
        for tid in task_ids:
            cells: list[str] = []
            for sk in slice_keys:
                matching = [
                    t
                    for t in trials
                    if t.task_id == tid
                    and t.adapter == sk[0]
                    and t.model == sk[1]
                    and t.mode == sk[4]
                    and t.grader_suite == sk[5]
                    and (
                        (t.verifier_adapter or t.adapter) == sk[2]
                        and (t.verifier_model or t.model) == sk[3]
                        if t.mode.value in {"verified", "verified_tiered", "best_of_2"}
                        else sk[2] is None and sk[3] is None
                    )
                ]
                if not matching:
                    cells.append("-")
                else:
                    c_ok = sum(
                        1
                        for t in matching
                        if (
                            t.certified_passed
                            if t.certified_passed is not None
                            else t.failure_class.value == "passed"
                        )
                    )
                    g_ok = sum(
                        1
                        for t in matching
                        if (t.candidate_passed if t.candidate_passed is not None else t.grade.passed)
                    )
                    cells.append(f"{c_ok}/{len(matching)} ({g_ok})")
            lines.append(f"| `{tid}` | " + " | ".join(cells) + " |")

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
