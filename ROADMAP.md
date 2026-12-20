# are-we-there-yet Roadmap & Session Handoff

## Current State (v0.4 — 20-Task Suite, Study v2 `k=3` + Cross-Model + Cross-Tier Complete)

- **Core harness (`src/awty/`):**
  - Strict Pydantic v2 schemas (`models.py`), isolated Git workspaces diffing against `baseline_sha` even if agents commit (`workspace.py`), deterministic Outcome Contract gate (`contract.py`), out-of-workspace tamper-proof hidden grading (`grader.py`).
  - **Execution-backed Independent Verifier with SHA-256 Effect Fencing:** Cryptographically detects read-only verifier workspace mutations (`verifier_mutated_workspace`), excludes verifier infra/rate-limit crashes from calibration metrics and retry loops.
  - **Post-Hoc Shadow Grading (Verifier Calibration):** Measures `true_catch`, `false_miss`, `false_rejection`, `true_approve`, **Verifier Precision & Recall**, **False-Rejection Tax**, and **Regressed-on-Retry** alongside `Pass@1`, `Pass^k`, prompt-cache hit rate, latency, and cost.
  - **Parallel Execution & Streaming Traces:** `--workers` (`ThreadPoolExecutor`), crash-safe incremental JSONL appends, multi-file `awty report`, and model/cross-model grouping (`adapter(model) -> verifier_adapter(verifier_model)`).
  - **Deadlock-Free Process-Tree Timeouts (`proc.py`):** File-backed `TemporaryFile` stdin/stdout/stderr + cross-platform `taskkill /T /F` (Windows) / `os.killpg` (POSIX), completely eliminating Windows pipe-inheritance and `_readerthread` deadlocks.
  - **Clean `CODEX_HOME` Isolation (`codex_cli.py`):** Default ephemeral `auth.json`-only `CODEX_HOME` eliminating personal `AGENTS.md`/skill contamination (-37% to -57% token swing).
- **20-Task Multi-Language Suite (`tasks/01`–`20` across Python 3.12 + Node.js 24):**
  - `01`–`14`: Distributed systems, API contracts, data migration, CLI JSON errors, retry budgets, generation-fenced sessions, 4-file org compute-quota cascade, fenced worker leases, rolling v1/v2 telemetry wire codec, atomic rate limiter, durable DAG checkpoints, Node.js HTTP idempotent checkout, plus 2 abstention traps (`07`, `13`).
  - `15`–`20`: 5-file SaaS invoicing with Hamilton penny allocation & credit memos, `asyncio` single-flight cache with leader-cancellation safety & SWR, persistent WAL inverted search index with torn-tail recovery, Node.js split-UTF-8 length-prefixed/NDJSON stream framer, Node.js optimistic UI state reconciler with mutation rebase & XSS-safe view, and subtle SEC-POL-09 RBAC abstention trap (`20`).
- **Benchmark Studies ([benchmarks/v1/RESULTS.md](benchmarks/v1/RESULTS.md) & [benchmarks/v2/RESULTS.md](benchmarks/v2/RESULTS.md)):**
  - 90+ live trials across `codex` (`gpt-6.3-astra` `k=3`, `gpt-5.6-luna`), `claude` (`claude-fable-5-2`), symmetric cross-model (`claude -> codex` & `codex -> claude`), and asymmetric cross-tier (`gpt-5.6-luna -> gpt-6.3-astra`).
  - Proven empirical findings: **17x false-rejection drop** from 1-sentence scope calibration (cutting verified latency from 3.0x → 1.55x baseline while boosting Pass@1 from 80.0% → 93.3%), **100% Verifier Recall (`5/5 true_catch`)** + live `BigInt` (`0n !== 0`) repair in `luna -> astra`, model-intrinsic Verifier Precision–Recall Frontier across `claude <-> codex`, and `-37% to -57%` token savings from `CODEX_HOME` isolation.

## Next Milestones (v1.0 Public Launch)

1. **Public Launch & Portfolio Artifacts (Ready Once Employer OSS Policy Confirmed):**
   - Publish `stevenmgordon/are-we-there-yet` publicly on GitHub with `benchmarks/v2/RESULTS.md` and SVG charts.
   - Publish GitHub profile README (`stevenmgordon/stevenmgordon`) pinning `awty` + `Maestro`, and post the LinkedIn Featured write-up backed by our v2 benchmark findings.
2. **Optional Future Expansion (`v1.1`):**
   - Optional Playwright real-browser DOM/event-loop task (`21_playwright_spa_state_bug`, opt-in extra).
   - Multi-trial (`k=3`) `claude -> claude` and `codex -> claude` with raised 300s verifier timeout for complete 2x2 confidence intervals.
