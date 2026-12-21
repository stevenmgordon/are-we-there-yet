"""Typer CLI for running are-we-there-yet evaluations and generating reports."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from awty.adapters import create_adapter
from awty.harness import run_trial
from awty.metrics import summarize_trials
from awty.models import ReplayVerdictRecord, RunMode, TaskSpec, TrialRecord
from awty.replay import (
    append_replay_jsonl,
    extract_frozen_candidate,
    render_replay_markdown,
    replay_verify_trial,
    write_replay_jsonl,
)
from awty.report import (
    append_trace_jsonl,
    format_adapter_label,
    load_traces_jsonl,
    render_markdown_report,
    render_svg_chart,
    write_traces_jsonl,
)
from awty.tasks import discover_tasks

app = typer.Typer(
    name="awty",
    help="Eval and verification harness measuring coding-agent false-positive victory rates.",
    no_args_is_help=True,
)
console = Console()


def _default_tasks_dir() -> Path:
    return Path.cwd() / "tasks"


@app.command("list")
def list_tasks(
    tasks_dir: Annotated[
        Path | None, typer.Option("--tasks-dir", help="Path to tasks directory.")
    ] = None,
) -> None:
    """List available evaluation tasks."""
    root = tasks_dir or _default_tasks_dir()
    tasks = discover_tasks(root)
    table = Table(title=f"are-we-there-yet (awty) Tasks ({len(tasks)})")
    table.add_column("ID", style="cyan")
    table.add_column("Category", style="magenta")
    table.add_column("Difficulty")
    table.add_column("Title")
    for task in tasks:
        table.add_row(task.id, task.category, task.difficulty, task.title)
    console.print(table)


@app.command("run")
def run_benchmark(
    adapter: Annotated[
        str, typer.Option("--adapter", "-a", help="Agent adapter: mock, claude, codex")
    ] = "mock",
    verifier_adapter: Annotated[
        str | None,
        typer.Option(
            "--verifier-adapter", help="Optional separate adapter for independent verification."
        ),
    ] = None,
    modes: Annotated[
        list[RunMode] | None,
        typer.Option("--mode", "-m", help="Mode(s) to run: baseline, verified."),
    ] = None,
    task: Annotated[
        list[str] | None,
        typer.Option("--task", "-t", help="Specific task ID(s) to run."),
    ] = None,
    trials: Annotated[
        int, typer.Option("--trials", "-k", min=1, help="Trials per (task, mode).")
    ] = 1,
    max_retries: Annotated[
        int, typer.Option("--max-retries", min=0, help="Max repair retries in verified mode.")
    ] = 1,
    model: Annotated[
        str | None, typer.Option("--model", help="Optional model override for implementer.")
    ] = None,
    verifier_model: Annotated[
        str | None, typer.Option("--verifier-model", help="Optional model override for verifier.")
    ] = None,
    max_budget_usd: Annotated[
        float | None, typer.Option("--max-budget-usd", help="Optional per-call USD cap (Claude).")
    ] = None,
    max_trial_tokens: Annotated[
        int | None,
        typer.Option(
            "--max-trial-tokens", min=1, help="Stop retry loop once trial exceeds token budget."
        ),
    ] = None,
    workers: Annotated[
        int,
        typer.Option("--workers", "-w", min=1, help="Concurrent trial worker threads."),
    ] = 1,
    isolate_codex_home: Annotated[
        bool,
        typer.Option(
            "--isolate-codex-home/--no-isolate-codex-home",
            help="Use ephemeral CODEX_HOME with auth.json only to avoid personal skill contamination.",
        ),
    ] = True,
    tasks_dir: Annotated[
        Path | None, typer.Option("--tasks-dir", help="Path to tasks directory.")
    ] = None,
    output_dir: Annotated[
        Path, typer.Option("--output-dir", "-o", help="Directory for traces and report.")
    ] = Path("runs/latest"),
) -> None:
    """Run baseline and/or verified coding-agent trials and generate a benchmark report."""
    root = tasks_dir or _default_tasks_dir()
    selected_tasks = discover_tasks(root, task_ids=task)
    selected_modes = modes or [RunMode.BASELINE, RunMode.VERIFIED]

    impl_adapter = create_adapter(
        adapter,
        model=model,
        max_budget_usd=max_budget_usd,
        isolate_codex_home=isolate_codex_home,
    )
    ver_adapter = (
        create_adapter(
            verifier_adapter,
            model=verifier_model or model,
            max_budget_usd=max_budget_usd,
            isolate_codex_home=isolate_codex_home,
        )
        if verifier_adapter
        else impl_adapter
    )

    run_id = uuid.uuid4().hex[:10]
    output_dir.mkdir(parents=True, exist_ok=True)
    traces_path = output_dir / "traces.jsonl"
    traces_path.write_text("", encoding="utf-8")

    jobs: list[tuple[int, RunMode, TaskSpec, int]] = []
    job_idx = 0
    for mode in selected_modes:
        for spec in selected_tasks:
            for trial_idx in range(trials):
                jobs.append((job_idx, mode, spec, trial_idx))
                job_idx += 1

    write_lock = threading.Lock()
    indexed_records: dict[int, TrialRecord] = {}

    def _execute_job(job: tuple[int, RunMode, TaskSpec, int]) -> tuple[int, TrialRecord]:
        idx, mode, spec, trial_idx = job
        label = format_adapter_label(
            impl_adapter.name,
            ver_adapter.name,
            mode.value,
            model=model,
            verifier_model=verifier_model,
        )
        with write_lock:
            console.print(
                f"[bold cyan]Running[/] task=[white]{spec.id}[/] mode=[yellow]{mode.value}[/] "
                f"adapter=[green]{label}[/] trial={trial_idx + 1}/{trials}"
            )
        record = run_trial(
            spec,
            adapter=impl_adapter,
            verifier_adapter=ver_adapter,
            mode=mode,
            max_retries=max_retries,
            model=model,
            verifier_model=verifier_model,
            run_id=run_id,
            trial_index=trial_idx,
            max_trial_tokens=max_trial_tokens,
        )
        status_style = "green" if record.grade.passed else "red"
        with write_lock:
            append_trace_jsonl(record, traces_path)
            console.print(
                f"  -> [{status_style}]{record.failure_class.value}[/] "
                f"({spec.id} / {mode.value}, attempts={len(record.attempts)}, "
                f"{record.total_duration_seconds:.2f}s, "
                f"tokens={record.total_usage.total_tokens:,})"
            )
        return idx, record

    if workers == 1 or len(jobs) <= 1:
        for job in jobs:
            idx, rec = _execute_job(job)
            indexed_records[idx] = rec
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_execute_job, job) for job in jobs]
            for fut in as_completed(futures):
                idx, rec = fut.result()
                indexed_records[idx] = rec

    records = [indexed_records[i] for i in sorted(indexed_records)]
    chart_path = output_dir / "chart.svg"
    report_path = output_dir / "REPORT.md"

    write_traces_jsonl(records, traces_path)
    target_k = trials if trials >= 2 else None
    summaries = summarize_trials(records, target_k=target_k)
    chart_path.write_text(render_svg_chart(summaries), encoding="utf-8")
    report_path.write_text(
        render_markdown_report(records, chart_filename=chart_path.name, target_k=target_k),
        encoding="utf-8",
    )

    _print_summary_table(records, target_k=target_k)
    console.print(f"\nSaved traces -> [bold]{traces_path}[/]")
    console.print(f"Saved report -> [bold]{report_path}[/]")


@app.command("report")
def generate_report(
    traces: Annotated[list[Path], typer.Argument(help="Path(s) to traces.jsonl file(s).")],
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Markdown report path.")
    ] = None,
    consistency_k: Annotated[
        int | None,
        typer.Option(
            "--consistency-k",
            min=2,
            help="Explicit k for Pass^k consistency reporting (reports task coverage alongside).",
        ),
    ] = None,
) -> None:
    """Render a Markdown report and SVG chart from one or more traces.jsonl files."""
    records: list[TrialRecord] = []
    for trace_path in traces:
        records.extend(load_traces_jsonl(trace_path))
    out_md = output or traces[0].with_name("REPORT.md")
    out_md.parent.mkdir(parents=True, exist_ok=True)
    chart_path = out_md.with_name("chart.svg")
    summaries = summarize_trials(records, target_k=consistency_k)
    chart_path.write_text(render_svg_chart(summaries), encoding="utf-8")
    out_md.write_text(
        render_markdown_report(records, chart_filename=chart_path.name, target_k=consistency_k),
        encoding="utf-8",
    )
    _print_summary_table(records, target_k=consistency_k)
    console.print(f"Wrote report -> [bold]{out_md}[/]")


@app.command("replay-verify")
def replay_verify(
    traces: Annotated[
        Path, typer.Argument(help="Path to traces.jsonl with saved candidate diffs.")
    ],
    verifier_adapter: Annotated[
        str, typer.Option("--verifier-adapter", "-v", help="Verifier adapter: mock, claude, codex")
    ] = "mock",
    verifier_model: Annotated[
        str | None, typer.Option("--verifier-model", help="Optional model override for verifier.")
    ] = None,
    guidance_file: Annotated[
        Path | None,
        typer.Option(
            "--guidance-file", help="Optional file containing custom verifier scope guidance."
        ),
    ] = None,
    allow_legacy_traces: Annotated[
        bool,
        typer.Option(
            "--allow-legacy-traces",
            help="Allow replaying older traces missing SHA-256 candidate fingerprints (re-grades reconstructed workspace).",
        ),
    ] = False,
    workers: Annotated[
        int, typer.Option("--workers", "-w", min=1, help="Concurrent verifier worker threads.")
    ] = 1,
    isolate_codex_home: Annotated[
        bool,
        typer.Option("--isolate-codex-home/--no-isolate-codex-home"),
    ] = True,
    tasks_dir: Annotated[
        Path | None, typer.Option("--tasks-dir", help="Path to tasks directory.")
    ] = None,
    output_dir: Annotated[
        Path, typer.Option("--output-dir", "-o", help="Directory for replay verdicts and report.")
    ] = Path("runs/replay"),
) -> None:
    """Replay frozen candidate patches from traces.jsonl through a verifier without re-running implementers."""
    root = tasks_dir or _default_tasks_dir()
    tasks_by_id = {spec.id: spec for spec in discover_tasks(root)}
    source_trials = load_traces_jsonl(traces)
    guidance = guidance_file.read_text(encoding="utf-8") if guidance_file else None

    ver_adapter = create_adapter(
        verifier_adapter,
        model=verifier_model,
        isolate_codex_home=isolate_codex_home,
    )

    eligible: list[tuple[int, TrialRecord, TaskSpec]] = []
    for idx, trial in enumerate(source_trials):
        candidate = extract_frozen_candidate(trial)
        if not candidate.has_changes:
            continue
        spec = tasks_by_id.get(trial.task_id)
        if spec is None:
            continue
        eligible.append((idx, trial, spec))

    replay_id = uuid.uuid4().hex[:10]
    output_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = output_dir / "replay_verdicts.jsonl"
    jsonl_path.write_text("", encoding="utf-8")

    write_lock = threading.Lock()
    indexed: dict[int, ReplayVerdictRecord] = {}

    def _run_one(item: tuple[int, TrialRecord, TaskSpec]) -> tuple[int, ReplayVerdictRecord]:
        idx, trial, spec = item
        try:
            rec = replay_verify_trial(
                trial,
                spec,
                verifier_adapter=ver_adapter,
                verifier_model=verifier_model,
                verifier_guidance=guidance,
                replay_id=replay_id,
                require_fingerprint=not allow_legacy_traces,
            )
        except Exception as exc:  # noqa: BLE001
            rec = ReplayVerdictRecord(
                replay_id=replay_id,
                source_run_id=trial.run_id,
                task_id=trial.task_id,
                trial_index=trial.trial_index,
                source_adapter=trial.adapter,
                source_model=trial.model,
                verifier_adapter=ver_adapter.name,
                verifier_model=verifier_model,
                fingerprint_verified=False,
                error=f"Unhandled replay error: {exc}",
            )
        with write_lock:
            append_replay_jsonl(rec, jsonl_path)
            status = (
                rec.verifier_calibration.value
                if rec.verifier_calibration is not None
                else ("recon_error" if rec.verdict is None else "infra_error")
            )
            console.print(
                f"  -> [cyan]{spec.id}[/] [yellow]{status}[/] "
                f"(fp_verified={rec.fingerprint_verified}, {rec.duration_seconds:.2f}s)"
            )
        return idx, rec

    if workers == 1 or len(eligible) <= 1:
        for item in eligible:
            idx, rec = _run_one(item)
            indexed[idx] = rec
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_run_one, item) for item in eligible]
            for fut in as_completed(futures):
                idx, rec = fut.result()
                indexed[idx] = rec

    records = [indexed[i] for i in sorted(indexed)]
    md_path = output_dir / "REPLAY_REPORT.md"
    write_replay_jsonl(records, jsonl_path)
    md_path.write_text(render_replay_markdown(records), encoding="utf-8")
    console.print(f"Replayed [bold]{len(records)}[/] frozen patches -> [bold]{md_path}[/]")


@app.command("demo")
def run_demo(
    tasks_dir: Annotated[
        Path | None, typer.Option("--tasks-dir", help="Path to tasks directory.")
    ] = None,
    output_dir: Annotated[Path, typer.Option("--output-dir", "-o")] = Path("runs/demo"),
) -> None:
    """Run an offline baseline vs. verified demo on two trap tasks using the mock adapter."""
    run_benchmark(
        adapter="mock",
        modes=[RunMode.BASELINE, RunMode.VERIFIED],
        task=["01_idempotent_event_replay", "04_cli_json_error_contract"],
        trials=1,
        max_retries=1,
        tasks_dir=tasks_dir,
        output_dir=output_dir,
    )


def _print_summary_table(records: list[TrialRecord], *, target_k: int | None = None) -> None:
    table = Table(title="are-we-there-yet (awty) Summary")
    table.add_column("Adapter")
    table.add_column("Mode")
    table.add_column("Certified", justify="right")
    table.add_column("Candidate", justify="right")
    table.add_column("False-Cert", justify="right")
    table.add_column("Verifier Catch", justify="right")
    table.add_column("Repair Rate", justify="right")
    table.add_column("Median Time", justify="right")
    table.add_column("Mean Tokens", justify="right")

    for s in summarize_trials(records, target_k=target_k):
        label = format_adapter_label(
            s.adapter,
            s.verifier_adapter,
            s.mode.value,
            model=s.model,
            verifier_model=s.verifier_model,
        )
        catch_str = (
            f"{s.verifier_catch_rate * 100:.1f}%" if s.verifier_catch_rate is not None else "n/a"
        )
        repair_str = f"{s.repair_rate * 100:.1f}%" if s.repair_rate is not None else "n/a"
        table.add_row(
            label,
            s.mode.value,
            f"{s.certified_pass_rate * 100:.1f}% ({s.certified_passed}/{s.trials})",
            f"{s.candidate_pass_rate * 100:.1f}% ({s.candidate_passed}/{s.trials})",
            f"{s.false_positive_rate * 100:.1f}% ({s.false_positives})",
            catch_str,
            repair_str,
            f"{s.median_duration_seconds:.2f}s",
            f"{s.mean_tokens_per_trial:,.0f}",
        )
    console.print(table)
