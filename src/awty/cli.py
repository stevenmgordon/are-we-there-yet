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
from awty.adjudication import (
    AdjudicationCandidate,
    append_adjudication_jsonl,
    create_adjudication_record,
    list_adjudication_candidates_from_replays,
    list_adjudication_candidates_from_trials,
    load_adjudications_jsonl,
    render_adjudication_queue_markdown,
)
from awty.grader import grade_workspace
from awty.harness import run_trial
from awty.metrics import summarize_trials
from awty.models import (
    AdjudicationLabel,
    GateMode,
    ReplayVerdictRecord,
    RunMode,
    TaskSpec,
    TrialRecord,
    VerifierCalibrationClass,
)
from awty.replay import (
    append_replay_jsonl,
    extract_frozen_candidate,
    load_replay_jsonl,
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
from awty.workspace import create_isolated_workspace

app = typer.Typer(
    name="awty",
    help="Eval and verification harness measuring coding-agent false-positive victory rates.",
    no_args_is_help=True,
)
adjudicate_app = typer.Typer(
    name="adjudicate",
    help="Adjudicate contested verifier decisions (e.g. hidden-grader-blind defects vs. nitpicks).",
    no_args_is_help=True,
)
app.add_typer(adjudicate_app, name="adjudicate")
console = Console()


def _default_tasks_dir() -> Path:
    cwd_tasks = Path.cwd() / "tasks"
    if cwd_tasks.is_dir():
        return cwd_tasks
    bundled = Path(__file__).resolve().parent / "_bundled_tasks"
    if bundled.is_dir():
        return bundled
    return cwd_tasks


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
        typer.Option(
            "--mode",
            "-m",
            help="Strategy mode(s): baseline, contracts, self_review, verified, verified_tiered, best_of_2.",
        ),
    ] = None,
    all_strategies: Annotated[
        bool,
        typer.Option(
            "--all-strategies",
            help="Run all 6 strategies (baseline, contracts, self_review, verified, verified_tiered, best_of_2).",
        ),
    ] = False,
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
    unsafe_bypass_sandbox: Annotated[
        bool,
        typer.Option(
            "--unsafe-bypass-sandbox",
            help="Explicit opt-in: bypass CLI sandbox/permission guards (needed on hosts where temp-dir sandboxes block execution).",
        ),
    ] = False,
    docker_grader_image: Annotated[
        str | None,
        typer.Option(
            "--docker-grader-image",
            help="Optional Docker image (e.g. awty-sandbox:latest) to run hidden graders inside a network-disabled container.",
        ),
    ] = None,
    grader_suite: Annotated[
        str,
        typer.Option(
            "--grader-suite",
            help="Hidden grader suite version: v1 (original) or v2 (includes upstreamed executable spec probes).",
        ),
    ] = "v1",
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
    if all_strategies:
        selected_modes = [
            RunMode.BASELINE,
            RunMode.CONTRACTS,
            RunMode.SELF_REVIEW,
            RunMode.VERIFIED,
            RunMode.VERIFIED_TIERED,
            RunMode.BEST_OF_2,
        ]
    else:
        selected_modes = modes or [RunMode.BASELINE, RunMode.VERIFIED]

    impl_adapter = create_adapter(
        adapter,
        model=model,
        max_budget_usd=max_budget_usd,
        isolate_codex_home=isolate_codex_home,
        unsafe_bypass_sandbox=unsafe_bypass_sandbox,
    )
    ver_adapter = (
        create_adapter(
            verifier_adapter,
            model=verifier_model or model,
            max_budget_usd=max_budget_usd,
            isolate_codex_home=isolate_codex_home,
            unsafe_bypass_sandbox=unsafe_bypass_sandbox,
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
            docker_grader_image=docker_grader_image,
            grader_suite=grader_suite,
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
    adjudications: Annotated[
        Path | None,
        typer.Option(
            "--adjudications",
            help="Optional adjudications.jsonl file to render Raw vs. Adjudicated calibration.",
        ),
    ] = None,
) -> None:
    """Render a Markdown report and SVG chart from one or more traces.jsonl files."""
    records: list[TrialRecord] = []
    for trace_path in traces:
        records.extend(load_traces_jsonl(trace_path))
    adj_records = load_adjudications_jsonl(adjudications) if adjudications else None
    out_md = output or traces[0].with_name("REPORT.md")
    out_md.parent.mkdir(parents=True, exist_ok=True)
    chart_path = out_md.with_name("chart.svg")
    summaries = summarize_trials(records, target_k=consistency_k)
    chart_path.write_text(render_svg_chart(summaries), encoding="utf-8")
    out_md.write_text(
        render_markdown_report(
            records,
            chart_filename=chart_path.name,
            target_k=consistency_k,
            adjudications=adj_records,
        ),
        encoding="utf-8",
    )
    _print_summary_table(records, target_k=consistency_k)
    console.print(f"Wrote report -> [bold]{out_md}[/]")


@app.command("replay-report")
def generate_replay_report(
    verdicts: Annotated[
        list[Path], typer.Argument(help="Path(s) to replay_verdicts.jsonl file(s).")
    ],
    output: Annotated[
        Path | None, typer.Option("--output", "-o", help="Markdown report path.")
    ] = None,
    adjudications: Annotated[
        Path | None,
        typer.Option(
            "--adjudications",
            help="Optional adjudications.jsonl file to render Raw vs. Adjudicated replay calibration.",
        ),
    ] = None,
) -> None:
    """Render a Markdown replay report from one or more replay_verdicts.jsonl files."""
    records: list[ReplayVerdictRecord] = []
    for path in verdicts:
        records.extend(load_replay_jsonl(path))
    adj_records = load_adjudications_jsonl(adjudications) if adjudications else None
    out_md = output or verdicts[0].with_name("REPLAY_REPORT.md")
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(
        render_replay_markdown(records, adjudications=adj_records),
        encoding="utf-8",
    )
    console.print(f"Wrote replay report ({len(records)} records) -> [bold]{out_md}[/]")


@adjudicate_app.command("queue")
def adjudicate_queue(
    source: Annotated[
        Path,
        typer.Argument(help="Path to traces.jsonl or replay_verdicts.jsonl to inspect."),
    ],
    adjudications: Annotated[
        Path | None,
        typer.Option("--adjudications", help="Existing adjudications.jsonl to filter out."),
    ] = None,
    include_false_misses: Annotated[
        bool,
        typer.Option(
            "--include-false-misses",
            help="Also queue false_miss decisions (e.g. to catch over-strict hidden graders).",
        ),
    ] = False,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Optional Markdown file to write the review queue."),
    ] = None,
) -> None:
    """List pending contested verifier decisions needing ground-truth adjudication."""
    existing = load_adjudications_jsonl(adjudications) if adjudications else []
    raw_lines = [ln.strip() for ln in source.read_text(encoding="utf-8").splitlines() if ln.strip()]

    candidates: list[AdjudicationCandidate] = []
    if raw_lines:
        # Auto-detect replay_verdicts.jsonl vs traces.jsonl.
        if '"replay_id"' in raw_lines[0]:
            replays = load_replay_jsonl(source)
            candidates = list_adjudication_candidates_from_replays(
                replays,
                existing=existing,
                include_false_misses=include_false_misses,
            )
        else:
            trials = load_traces_jsonl(source)
            candidates = list_adjudication_candidates_from_trials(
                trials,
                existing=existing,
                include_false_misses=include_false_misses,
            )

    table = Table(title=f"Adjudication Queue ({len(candidates)} pending)")
    table.add_column("Run ID", style="cyan")
    table.add_column("Task")
    table.add_column("Trial/Att", justify="right")
    table.add_column("Calibration", style="yellow")
    table.add_column("Verifier")
    table.add_column("Summary")

    for c in candidates:
        ver = (
            f"{c.verifier_adapter}({c.verifier_model})"
            if c.verifier_model
            else (c.verifier_adapter or "-")
        )
        table.add_row(
            c.source_run_id,
            c.task_id,
            f"{c.trial_index}/{c.attempt}",
            c.original_calibration.value,
            ver,
            c.verifier_summary[:80],
        )
    console.print(table)

    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        adj_label = str(adjudications) if adjudications else "adjudications.jsonl"
        output.write_text(
            render_adjudication_queue_markdown(candidates, adjudications_path=adj_label),
            encoding="utf-8",
        )
        console.print(f"Wrote adjudication queue -> [bold]{output}[/]")


@adjudicate_app.command("record")
def adjudicate_record(
    adjudications: Annotated[
        Path,
        typer.Option("--adjudications", "-o", help="Path to adjudications.jsonl to append to."),
    ],
    run_id: Annotated[str, typer.Option("--run-id", help="Source TrialRecord run_id.")],
    task_id: Annotated[str, typer.Option("--task-id", help="Task ID.")],
    label: Annotated[
        AdjudicationLabel,
        typer.Option(
            "--label",
            help="Adjudication label: genuine_defect, contrived_nitpick, spec_ambiguity, grader_bug.",
        ),
    ],
    rationale: Annotated[
        str, typer.Option("--rationale", help="Evidence-backed justification for the adjudication.")
    ],
    trial_index: Annotated[int, typer.Option("--trial-index", min=0)] = 0,
    attempt: Annotated[int, typer.Option("--attempt", min=1)] = 1,
    original_calibration: Annotated[
        VerifierCalibrationClass,
        typer.Option("--original-calibration"),
    ] = VerifierCalibrationClass.FALSE_REJECTION,
    replay_id: Annotated[str | None, typer.Option("--replay-id")] = None,
    patch_hash: Annotated[
        str | None,
        typer.Option(
            "--patch-hash", help="Optional canonical SHA-256 hash of candidate_fingerprint."
        ),
    ] = None,
    verifier_adapter: Annotated[str | None, typer.Option("--verifier-adapter")] = None,
    verifier_model: Annotated[str | None, typer.Option("--verifier-model")] = None,
    adjudicator: Annotated[str, typer.Option("--adjudicator")] = "human",
    repro_command: Annotated[str | None, typer.Option("--repro-command")] = None,
    grader_issue_filed: Annotated[
        bool, typer.Option("--grader-issue-filed/--no-grader-issue-filed")
    ] = False,
) -> None:
    """Record a single ground-truth adjudication into adjudications.jsonl."""
    rec = create_adjudication_record(
        source_run_id=run_id,
        task_id=task_id,
        trial_index=trial_index,
        attempt=attempt,
        original_calibration=original_calibration,
        label=label,
        rationale=rationale,
        adjudicator=adjudicator,
        replay_id=replay_id,
        patch_fingerprint_hash=patch_hash,
        verifier_adapter=verifier_adapter,
        verifier_model=verifier_model,
        repro_command=repro_command,
        grader_issue_filed=grader_issue_filed,
    )
    append_adjudication_jsonl(rec, adjudications)
    console.print(
        f"Recorded adjudication [bold]{rec.adjudication_id}[/] "
        f"([yellow]{rec.label.value}[/]) for [cyan]{rec.task_id}[/] -> [bold]{adjudications}[/]"
    )


@adjudicate_app.command("summary")
def adjudicate_summary(
    adjudications: Annotated[Path, typer.Argument(help="Path to adjudications.jsonl file.")],
) -> None:
    """Summarize recorded ground-truth adjudications and hidden-grader-blind defects."""
    records = load_adjudications_jsonl(adjudications)
    table = Table(title=f"Recorded Adjudications ({len(records)})")
    table.add_column("ID", style="cyan")
    table.add_column("Task")
    table.add_column("Orig Cal")
    table.add_column("Label", style="yellow")
    table.add_column("Adjudicator")
    table.add_column("Rationale")
    for r in records:
        table.add_row(
            r.adjudication_id,
            r.task_id,
            r.original_calibration.value,
            r.label.value,
            r.adjudicator,
            r.rationale[:80],
        )
    console.print(table)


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
    unsafe_bypass_sandbox: Annotated[
        bool,
        typer.Option(
            "--unsafe-bypass-sandbox",
            help="Explicit opt-in: bypass CLI sandbox/permission guards for verifier execution.",
        ),
    ] = False,
    docker_grader_image: Annotated[
        str | None,
        typer.Option(
            "--docker-grader-image",
            help="Optional Docker image to isolate hidden re-grading for legacy traces.",
        ),
    ] = None,
    gate_mode: Annotated[
        GateMode,
        typer.Option(
            "--gate-mode",
            help="Verifier decision gate: binary or severity_tiered (blocking vs. advisory findings).",
        ),
    ] = GateMode.BINARY,
    grader_suite: Annotated[
        str,
        typer.Option(
            "--grader-suite",
            help="Hidden grader suite for ground-truth calibration: v1 or v2.",
        ),
    ] = "v1",
    attempt: Annotated[
        str,
        typer.Option(
            "--attempt",
            help="Which saved candidate attempt to extract from each trial: first or final.",
        ),
    ] = "first",
    mode_filter: Annotated[
        list[RunMode] | None,
        typer.Option(
            "--mode-filter",
            help="Optional trial mode filter(s) when replaying a multi-strategy traces.jsonl.",
        ),
    ] = None,
    regrade: Annotated[
        bool,
        typer.Option(
            "--regrade",
            help="Force fresh hidden grading of each reconstructed workspace against --grader-suite.",
        ),
    ] = False,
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
        unsafe_bypass_sandbox=unsafe_bypass_sandbox,
    )

    allowed_modes = set(mode_filter) if mode_filter else None
    eligible: list[tuple[int, TrialRecord, TaskSpec]] = []
    for idx, trial in enumerate(source_trials):
        if allowed_modes is not None and trial.mode not in allowed_modes:
            continue
        candidate = extract_frozen_candidate(trial, attempt_selector=attempt)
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
                docker_grader_image=docker_grader_image,
                gate_mode=gate_mode,
                grader_suite=grader_suite,
                attempt_selector=attempt,
                force_regrade=regrade,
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


@app.command("verify-traces")
def verify_traces(
    traces: Annotated[
        Path, typer.Argument(help="Path to traces.jsonl to verify offline against SHA-256 fingerprints.")
    ],
    grader_suite: Annotated[
        str,
        typer.Option("--grader-suite", help="Hidden grader suite to re-grade against: v1 or v2."),
    ] = "v1",
    attempt: Annotated[
        str,
        typer.Option("--attempt", help="Candidate attempt to reconstruct: first or final."),
    ] = "final",
    docker_grader_image: Annotated[
        str | None,
        typer.Option("--docker-grader-image", help="Optional Docker sandbox image for re-grading."),
    ] = None,
    tasks_dir: Annotated[
        Path | None, typer.Option("--tasks-dir", help="Path to tasks directory.")
    ] = None,
) -> None:
    """Offline integrity check: reconstruct every patch, verify SHA-256 hashes, and re-grade."""
    root = tasks_dir or _default_tasks_dir()
    tasks_by_id = {spec.id: spec for spec in discover_tasks(root)}
    records = load_traces_jsonl(traces)

    checked = 0
    fp_ok = 0
    fp_missing = 0
    fp_mismatches = 0
    grade_passed = 0
    grade_disagreements = 0

    for idx, trial in enumerate(records):
        spec = tasks_by_id.get(trial.task_id)
        if spec is None:
            console.print(f"[red]Missing task definition for[/] {trial.task_id}")
            fp_mismatches += 1
            continue
        candidate = extract_frozen_candidate(trial, attempt_selector=attempt)
        checked += 1
        with create_isolated_workspace(spec.workspace_template_dir) as ws:
            if (
                candidate.template_fingerprint is not None
                and ws.file_fingerprint() != candidate.template_fingerprint
            ):
                console.print(
                    f"[red]TEMPLATE MISMATCH[/] row={idx} task={trial.task_id} run={trial.run_id}"
                )
                fp_mismatches += 1
                continue
            if candidate.tracked_patch_b64 is not None:
                ws.apply_lossless_patch(candidate.tracked_patch_b64, candidate.untracked_files_b64)
            elif candidate.attempt_diff.strip():
                ws.apply_saved_diff(candidate.attempt_diff)

            if candidate.candidate_fingerprint is None:
                fp_missing += 1
            elif ws.file_fingerprint() == candidate.candidate_fingerprint:
                fp_ok += 1
            else:
                console.print(
                    f"[red]CANDIDATE SHA-256 MISMATCH[/] row={idx} task={trial.task_id} run={trial.run_id}"
                )
                fp_mismatches += 1
                continue

            grade = grade_workspace(
                spec,
                ws,
                docker_grader_image=docker_grader_image,
                grader_suite=grader_suite,
            )
            if grade.passed:
                grade_passed += 1
            if grader_suite == trial.grader_suite and attempt == "final":
                recorded = (
                    trial.candidate_passed
                    if trial.candidate_passed is not None
                    else trial.grade.passed
                )
                if not trial.expect_blocked and grade.passed != recorded:
                    grade_disagreements += 1

    table = Table(title=f"Offline Trace Verification ({traces.name}, suite={grader_suite}, attempt={attempt})")
    table.add_column("Metric")
    table.add_column("Count", justify="right")
    table.add_row("Trials checked", str(checked))
    table.add_row("SHA-256 verified", str(fp_ok))
    table.add_row("Missing fingerprint", str(fp_missing))
    table.add_row("SHA-256 / template mismatches", str(fp_mismatches))
    table.add_row(f"Hidden grader passed ({grader_suite})", f"{grade_passed}/{checked}")
    if attempt == "final":
        table.add_row("Same-suite grade disagreements", str(grade_disagreements))
    console.print(table)
    if fp_mismatches > 0:
        raise typer.Exit(code=1)


@app.command("demo")
def run_demo(
    tasks_dir: Annotated[
        Path | None, typer.Option("--tasks-dir", help="Path to tasks directory.")
    ] = None,
    all_strategies: Annotated[
        bool,
        typer.Option(
            "--all-strategies",
            help="Run all 6 orchestration strategies (baseline, contracts, self_review, verified, verified_tiered, best_of_2).",
        ),
    ] = False,
    output_dir: Annotated[Path, typer.Option("--output-dir", "-o")] = Path("runs/demo"),
) -> None:
    """Run an offline orchestration demo on two trap tasks using the mock adapter."""
    run_benchmark(
        adapter="mock",
        modes=None if all_strategies else [RunMode.BASELINE, RunMode.VERIFIED],
        all_strategies=all_strategies,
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
    table.add_column("Cert/100k", justify="right")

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
        eff_str = (
            f"{s.certified_per_100k_tokens:.2f}"
            if s.certified_per_100k_tokens is not None
            else "n/a"
        )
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
            eff_str,
        )
    console.print(table)
