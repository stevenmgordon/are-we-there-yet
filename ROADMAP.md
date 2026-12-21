# are-we-there-yet (`awty`) Roadmap

## Current State (v0.7 — Hardened Measurement, Lossless Replay & Ground-Truth Adjudication)

- **Core harness (`src/awty/`):**
  - Strict Pydantic v2 schemas (`models.py`), isolated Git workspaces diffing against `baseline_sha` even if agents commit (`workspace.py`), deterministic Outcome Contract gate (`contract.py`), and out-of-workspace hidden grading using `python -I` (`PYTHONSAFEPATH=1`), `--noconftest`, and a dedicated `pytest.ini` so agent-written root `pytest.py`, `sitecustomize.py`, `conftest.py`, or config files cannot hijack grading (`grader.py`).
  - **Execution-Backed Independent Verifier with Rollback & Schema Integrity:** Snapshots workspace files and `git HEAD` via SHA-256 before verification, rolls back any accidental verifier writes, and enforces strict JSON-boolean schema validation (`harness.py`). Verifier crashes, malformed schemas, and fence violations are classified as `verifier_error`—never fed to implementers as repair feedback and excluded from calibration.
  - **Candidate Correctness vs. Certified Success & Shadow Calibration:** Independently reports **Candidate Pass**, **Certified Success**, **False Certification**, **Unnecessary Rejection** (`unnecessary_rejection`), **Safe Rejection** (`verifier_rejected` + `contract_violation`), Verifier Precision & Recall, True Repair Rate (only when Attempt 1 actually failed), Regressed-on-Retry, and full-coverage `Pass^k` (or explicit `--consistency-k` with coverage).
  - **Lossless, SHA-256-Verified Verifier Replay (`awty replay-verify` & `awty replay-report`):** Captures complete untruncated binary tracked diffs, raw untracked files, and SHA-256 template/candidate fingerprints in `traces.jsonl`; verifies byte-for-byte reconstruction equality before replaying across verifier models or `--guidance-file` prompts, with crash-safe incremental JSONL streaming (`replay.py`, `cli.py`).
  - **Ground-Truth Adjudication (`awty adjudicate`):** Structured `AdjudicationRecord` JSONL schema (`genuine_defect`, `contrived_nitpick`, `spec_ambiguity`, `grader_bug`), review queue export (`awty adjudicate queue`), CLI recording/summary (`awty adjudicate record` / `summary`), and non-destructive **Raw vs. Adjudicated** comparison tables in `awty report --adjudications` and `awty replay-report --adjudications` (`adjudication.py`, `report.py`, `replay.py`).
  - **Parallel Execution, Streaming Traces & Process-Tree Cleanup:** `--workers`, incremental JSONL appends, file-backed `TemporaryFile` subprocess I/O with process-tree/process-group cleanup (`proc.py`), and default ephemeral `auth.json`-only `CODEX_HOME` isolation (`codex_cli.py`).
- **20-Task Multi-Language Suite (`tasks/01`–`20` across Python 3.12 + Node.js 24):**
  - Distributed systems, concurrency, rolling wire-schema compatibility, durable WAL search index, streaming UTF-8 framers, optimistic UI state reconciliation, multi-file quota cascades, SaaS invoicing, and 3 abstention traps (`07`, `13`, `20`).
- **Pilot Benchmark Studies ([benchmarks/v1/RESULTS.md](benchmarks/v1/RESULTS.md) & [benchmarks/v2/RESULTS.md](benchmarks/v2/RESULTS.md)):**
  - 90+ live trials exploring the False-Rejection Tax, Verifier Precision–Recall trade-off, cross-tier verification (`gpt-5.6-luna -> gpt-6.3-astra`), and hidden-grader-blind bugs.

## Next Milestones (v1.0 Controlled Orchestration Study)

1. **Equal-Budget Orchestration Comparison (Controlled Replay Study):**
   - Compare five strategies under equivalent token budgets: single implementer, implementer + self-review, implementer + deterministic contracts, implementer + independent verifier, and best-of-2 independent implementations.
   - Freeze a lossless, SHA-256-verified candidate-patch corpus, adjudicate contested false rejections with `awty adjudicate`, and use `awty replay-verify` to sweep verifier prompts and models with zero implementer variance, confidence intervals, and **Certified Success per Dollar** comparisons.
2. **Optional Containerized Sandbox Backend:**
   - Add an optional Docker-backed `WorkspaceBackend` for environments that need OS-level host containment.
