# are-we-there-yet (`awty`) Roadmap

## Current State (v0.5 — Hardened Measurement & Frozen-Patch Verifier Replay)

- **Core harness (`src/awty/`):**
  - Strict Pydantic v2 schemas (`models.py`), isolated Git workspaces diffing against `baseline_sha` even if agents commit (`workspace.py`), deterministic Outcome Contract gate (`contract.py`), out-of-workspace hidden grading with `--noconftest` and isolated `pytest.ini` (`grader.py`).
  - **Execution-Backed Independent Verifier with Rollback Check:** Snapshots workspace files and `git HEAD` via SHA-256 before verification and automatically rolls back any accidental verifier writes (`workspace.py`, `harness.py`). Excludes verifier infra/rate-limit crashes from calibration metrics and retry loops.
  - **Post-Hoc Shadow Grading (Verifier Calibration):** Measures `true_catch`, `false_miss`, `false_rejection`, `true_approve`, Verifier Precision & Recall, False-Rejection Tax, True Repair Rate (only when Attempt 1 actually failed), Regressed-on-Retry, and `Pass^k` (only for `k >= 2`). Distinct `verifier_rejected` vs. `blocked_honestly` failure classes; crashes/timeouts never pass abstention tasks.
  - **Controlled Verifier Replay (`awty replay-verify`):** Reconstructs frozen candidate diffs from saved `traces.jsonl` and replays them across verifier models or custom prompt guidance (`--guidance-file`) with zero implementer sampling variance (`replay.py`).
  - **Parallel Execution, Streaming Traces & Deadlock-Free Timeouts:** `--workers`, incremental JSONL appends, file-backed `TemporaryFile` subprocess I/O with process-tree termination (`proc.py`), and default ephemeral `auth.json`-only `CODEX_HOME` isolation (`codex_cli.py`).
- **20-Task Multi-Language Suite (`tasks/01`–`20` across Python 3.12 + Node.js 24):**
  - Distributed systems, concurrency, rolling wire-schema compatibility, durable WAL search index, streaming UTF-8 framers, optimistic UI state reconciliation, multi-file quota cascades, SaaS invoicing, and 3 abstention traps (`07`, `13`, `20`).
- **Pilot Benchmark Studies ([benchmarks/v1/RESULTS.md](benchmarks/v1/RESULTS.md) & [benchmarks/v2/RESULTS.md](benchmarks/v2/RESULTS.md)):**
  - 90+ live trials exploring the False-Rejection Tax, Verifier Precision–Recall trade-off, cross-tier verification (`gpt-5.6-luna -> gpt-6.3-astra`), and hidden-grader-blind bugs.

## Next Milestones (v1.0 Controlled Orchestration Study)

1. **Equal-Budget Orchestration Comparison (Controlled Replay Study):**
   - Compare five strategies under equivalent token budgets: single implementer, implementer + self-review, implementer + deterministic contracts, implementer + independent verifier, and best-of-2 independent implementations.
   - Freeze a clean candidate-patch corpus and use `awty replay-verify` to sweep verifier prompts and models with zero implementer variance and proper confidence intervals.
2. **Adjudication Tag for Hidden-Grader-Blind Bugs:**
   - Add an optional human/adjudicated label distinguishing contrived false rejections from genuine defects missed by hidden tests (like the Task 18 CRLF split bug).
3. **Optional Containerized Sandbox Backend:**
   - Add an optional Docker-backed `WorkspaceBackend` for environments that need OS-level host containment.
