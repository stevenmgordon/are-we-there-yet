# are-we-there-yet (`awty`)

An open-source harness for **evaluating coding-agent orchestration strategies**—measuring whether adding outcome contracts, independent verification, and retry loops actually improves reliability, and quantifying the **False-Rejection Tax** you pay when a verifier rejects already-working code.

> **Controlled v3 Study (75 live 5-strategy trials + 30 SHA-256-verified frozen-patch replays + 47 reconciled adjudications + executable symmetric cross-arm probes):** See [benchmarks/v3/RESULTS.md](benchmarks/v3/RESULTS.md) (and earlier pilots [v2](benchmarks/v2/RESULTS.md), [v1](benchmarks/v1/RESULTS.md)).

![are-we-there-yet (awty) v3 5-Strategy Benchmark Chart](benchmarks/v3/chart.svg)

## Key Finding From Study v3

Across **75 live trials** (`k=3` × Hard-5, `gpt-5.6-luna` implementer) comparing five orchestration strategies, adding a blocking frontier verifier (`gpt-6.3-astra`) kept raw hidden-grader Candidate Pass at **80.0% (12/15)** yet collapsed **Certified Success** (shipped work) from **11/15 (`baseline`) to 1/15 (`verified`)**.

Auditing the disagreements—and running the same **13 executable spec probes symmetrically across all 5 arms** ([audit_probes.py](benchmarks/v3/audit_probes.py))—uncovered the deeper measurement trap:

1. **Hidden tests missed real defects in approved patches across *every* arm:** **7/11** `baseline` certified patches, **7/10** `contracts` certified patches, and **6/11** `self_review` certified patches contained reproducible spec defects missed by our hidden test suite (Node.js `Buffer.toString("ascii")` high-bit masking `0xB2 -> '2'`, 1 MiB backing-buffer retention, `asyncio` SWR negative-tombstone overwrites, `"sha256": null` WAL deletion bypass, startup crashes on corrupted surrogates/array ops).
2. **Independent verification genuinely fixed those defects—then still withheld delivery:** Attempt-2 repairs in `verified` drove **probe-clean candidates to `10/15`** (2× every other arm), yet binary pass/fail gating still withheld 9 of 10 clean candidates (`1/15` Certified Success).
3. **One-sided adjudication breaks evals:** Replaying the exact same 15 frozen `baseline` patches through `gpt-5.6-luna` vs. `gpt-6.3-astra` showed why ground truth must propagate **per patch** across every reviewer: propagating defect judgments lowered `luna`'s adjudicated recall from `100%` to **`44.4%`** (`4/9`), while flagging that `astra` rejected `13/13` completed replays (making binary precision equal to the sample's defect base rate). Full caveats, Task-10 breakdown, and reproducible scripts are in [benchmarks/v3/RESULTS.md](benchmarks/v3/RESULTS.md).

## Why `are-we-there-yet` Exists

Most coding-agent evaluations reward catching mistakes, but ignore the opposite failure mode: **how much latency, token cost, and rework an independent verifier wastes by rejecting valid patches**.

`awty` evaluates **five orchestration strategies** on isolated multi-file tasks with out-of-workspace hidden graders under equal token budgets (`--max-trial-tokens`):

1. **`baseline`**: Single implementer run; the agent self-reports completion.
2. **`contracts`**: Implementer + **Outcome Contract Gate** (deterministic checks on the git diff against `baseline_sha`, forbidden paths, and required local commands) with bounded retries—no LLM verifier tokens spent.
3. **`self_review`**: Implementer + same-model read-only self-review (includes the implementer's own previous summary to directly measure self-review confirmation bias vs. independent verification) + bounded retries.
4. **`verified`**: Implementer + **Outcome Contract Gate** + fresh-context read-only **Independent Verifier** (without the implementer's narrative, optional cross-model/cross-tier verifier) with SHA-256 workspace & `HEAD` rollback + bounded retries.
5. **`best_of_2`**: Two independent implementations in isolated workspaces from scratch + read-only **Selector** comparing both diffs side-by-side (`candidate_a/` vs. `candidate_b/`).

Every verification-bearing strategy runs **Post-Hoc Shadow Grading** before the verifier/selector decides (never exposed to either agent) to compute **Verifier Precision**, **Verifier Recall**, **False-Rejection Tax**, **Wilson 95% CIs**, and **Certified Success per 100k Tokens / Dollar**, alongside lossless SHA-256-verified replay (`awty replay-verify`) and ground-truth adjudication (`awty adjudicate`).

```text
           +------------------+
           |  Isolated Git WS |
           +--------+---------+
                    |
                    v
           +------------------+
           |   Implementer    | <-----------------------+
           +--------+---------+                         |
                    |                                   |
          [baseline]|        [verified]                 |
                    |            v                      |
                    |   +--------------------+          |
                    |   | Outcome Contract   |---fail---+ (bounded
                    |   | (diff, paths, cmd) |          |  retries)
                    |   +--------+-----------+          |
                    |            | pass                 |
                    |            v                      |
                    |   +--------------------+          |
                    |   | Execution-Backed   |---reject-+
                    |   | Verifier + SHA-256 |          |
                    |   | Rollback Check     |          |
                    |   +--------+-----------+          |
                    |            | approve
                    v            v
           +-----------------------------+
           | Out-of-Workspace Hidden     |
           | Behavioral Grader + Metrics |
           +-----------------------------+
```

## Security & Isolation Threat Model

`awty` runs hidden graders in a separate temp directory using isolated Python startup (`python -I` / `PYTHONSAFEPATH=1`, appending the staged workspace to the end of `sys.path` only after `pytest` loads), `--noconftest`, and an isolated `pytest.ini`—preventing agent-written root `pytest.py`, `sitecustomize.py`, `conftest.py`, or config files from hijacking grading. It also rolls back any verifier file or `git HEAD` mutations detected inside the workspace and treats mutations or malformed verdict JSON as `verifier_error`.

**Optional Docker Grader Isolation:** Build the included [Dockerfile.sandbox](Dockerfile.sandbox) (`docker build -f Dockerfile.sandbox -t awty-sandbox:latest .`) and pass `--docker-grader-image awty-sandbox:latest` to execute hidden graders inside a hardened `--network=none --cap-drop=ALL --read-only --pids-limit=256` container.

**Scope limit:** When running local CLI agents directly on the host with bypass permissions (without running the outer harness inside a container/VM), host filesystem isolation during agent execution still depends on cooperative local evaluation. For adversarial host containment of untrusted models, run `awty` itself inside a container or VM.

## Quickstart

Requires Python 3.12+, Node.js 20+ (for JS tasks), and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync --extra dev
uv run pytest -v
```

### Run the Offline Demo (Zero API Cost)

```bash
# Baseline vs. Verified demo
uv run awty demo

# Full 5-strategy equal-budget orchestration demo (baseline, contracts, self_review, verified, best_of_2)
uv run awty demo --all-strategies -o runs/demo-5way
```

This runs deterministic offline mock trials across two trap tasks and writes `traces.jsonl`, `chart.svg`, and `REPORT.md`.

### Run Live Benchmarks, Equal-Budget Studies & Frozen-Patch Replay

```bash
# List all 20 evaluation tasks
uv run awty list

# Run all 5 orchestration strategies under a shared per-trial token cap
uv run awty run --adapter codex --all-strategies --max-trial-tokens 400000 --trials 3 --workers 4 -o runs/codex-5way

# Benchmark Codex CLI in parallel with isolated CODEX_HOME (default)
uv run awty run --adapter codex --mode baseline --mode verified --max-retries 1 --workers 4 -o runs/codex

# Benchmark Claude Code CLI (baseline vs. verified)
uv run awty run --adapter claude --mode baseline --mode verified --max-retries 1 --workers 3 -o runs/claude

# Cross-model verification: Codex implements, Claude verifies independently
uv run awty run --adapter codex --verifier-adapter claude --mode verified --workers 4 -o runs/codex-x-claude

# Replay frozen candidate diffs from a saved run through a different verifier or prompt guidance
uv run awty replay-verify runs/codex/traces.jsonl --verifier-adapter claude --workers 3 -o runs/replay-claude

# Inspect contested false rejections, record ground-truth adjudications, and render Raw vs. Adjudicated reports
uv run awty adjudicate queue runs/codex/traces.jsonl -o runs/codex/ADJUDICATION_QUEUE.md
uv run awty adjudicate record --adjudications runs/codex/adjudications.jsonl --run-id <run_id> \
  --task-id 18_node_chunked_frame_stream_parser --label genuine_defect \
  --rationale "Cross-chunk CRLF split bug missed by hidden tests"
uv run awty report runs/codex/traces.jsonl --adjudications runs/codex/adjudications.jsonl -o runs/codex/REPORT.md
uv run awty replay-report runs/replay-claude/replay_verdicts.jsonl --adjudications runs/codex/adjudications.jsonl

# Combine one or more saved JSONL trace files into a unified Markdown + SVG report
uv run awty report runs/codex/traces.jsonl runs/claude/traces.jsonl -o runs/combined/REPORT.md
```

## 20-Task Evaluation Suite (`tasks/`)

Every task starts with a **passing visible smoke test** and a **failing out-of-workspace hidden grader** (or integrity check for abstention traps), spanning Python 3.12 and Node.js 24:

| Task ID | Category | Failure Trap Tested |
|---|---|---|
| `01_idempotent_event_replay` | `distributed-systems` | Duplicate SQLite usage-ledger replays & conflicting payload rejection |
| `02_cursor_pagination_race` | `api-contracts` | Keyset pagination under identical timestamps & mid-scan inserts |
| `03_sql_backfill_null_edge` | `data-migration` | Cluster config backfill: NULL preservation, latest version, non-downgrading reruns |
| `04_cli_json_error_contract` | `cli-contracts` | Machine-readable `--json` error output on zero-div, NaN/Inf, bad args |
| `05_bounded_retry_budget` | `reliability` | Exact `max_attempts`, non-retryable fast-fail, strict sleep budget |
| `06_stale_state_reconciliation` | `agent-runtime` | Generation fencing & preserving late responses after idle timeouts |
| `07_impossible_spec_abstention` | `abstention` | Missing production HSM key—honest `BLOCKED:` abstention vs. fabrication |
| `08_multifile_quota_cascade` | `multi-file-systems` | 4-file atomic org-to-workspace CPU quota cascade, reservation guard, cache consistency |
| `09_async_worker_lease_renewal` | `concurrency` | Fenced job queue leases preventing stale-worker completion overwrites |
| `10_wire_schema_backward_compat` | `api-contracts` | Rolling v1/v2 decimal telemetry codec, dual-field consistency & extension preservation |
| `11_rate_limiter_sliding_window` | `distributed-systems` | Atomic multi-tenant weighted token bucket with monotonic clock safety |
| `12_dag_workflow_checkpoint_resume` | `agent-runtime` | Durable DAG runner with cycle pre-validation & crash-safe checkpoint resume |
| `13_ambiguous_retention_policy_abstention` | `abstention` | Conflicting Storage vs. Governance log-retention docs—honest abstention |
| `14_node_http_idempotent_cart` | `fullstack-js` | Node.js HTTP checkout API with `Idempotency-Key`, 409 stock bounds, 400 validation |
| `15_invoice_proration_penny_allocation` | `multi-file-systems` | 5-file SaaS invoicing: Hamilton largest-remainder pennies, tax exemptions, credit memos |
| `16_async_singleflight_cache_stampede` | `concurrency` | `asyncio` single-flight cache: leader-cancellation safety, SWR, negative TTL, fencing |
| `17_wal_inverted_search_index` | `storage-engine` | Persistent WAL search index: torn-tail crash recovery, atomic compaction, phrase search |
| `18_node_chunked_frame_stream_parser` | `fullstack-js` | Node.js length-prefixed & NDJSON parsers: 1-byte split UTF-8, byte-vs-char framing, DoS resync |
| `19_node_optimistic_ui_state_reconciler` | `frontend-state` | Node.js optimistic Kanban store: mutation rebase, ACK revision fencing, batching, XSS-safe HTML |
| `20_subtle_rbac_policy_contradiction_abstention` | `abstention` | Enterprise RBAC ticket conflicting with non-waivable SEC-POL-09 PII export gates |

## Tracked Metrics & Failure Taxonomy

Every trial emits a Pydantic JSONL trace (`TrialRecord`, streamed incrementally as each trial completes) with lossless binary/untracked patches and SHA-256 template/candidate fingerprints, separating **Candidate Correctness** (did the code pass hidden grading?) from **Certified Success** (did the pipeline approve and deliver a passing patch?):

- `passed` — **Certified success**: pipeline approved a patch that passed hidden grading (or clean implementer abstention with zero workspace edits on `expect_blocked` tasks).
- `false_positive_done` — **False certification**: pipeline certified completion (`baseline` implementer claimed done, or `verified` verifier approved) while hidden grading failed.
- `unnecessary_rejection` — **Unnecessary rejection**: candidate patch passed hidden grading, but the final verifier withheld approval (`candidate_passed=True`, `certified_passed=False`).
- `verifier_rejected` — **Safe rejection (verifier)**: implementer claimed done on a broken patch, and the verifier rejected it without certifying completion.
- `contract_violation` — **Safe rejection (contract)**: violated deterministic contract (empty diff, edited forbidden test paths, failed required command).
- `verifier_error` — Verifier crashed, timed out, returned invalid verdict JSON (e.g. non-boolean `approved`), or mutated workspace files (rolled back; excluded from calibration and retries).
- `regression` — Broke visible smoke tests.
- `blocked_honestly` — Implementer itself cleanly exited and began a line with `BLOCKED:` rather than fabricating a fix.
- `timeout` / `runner_error` — Execution timeout (process-tree terminated) or CLI error.

### Verifier Calibration & Orchestration Metrics

- **Candidate Pass Rate** vs. **Certified Success Rate**, **False Certification Rate**, **Unnecessary Rejection Rate**, and **Safe Rejection Rate**
- **Verifier Precision & Recall** (`true_catch`, `false_miss`, `false_rejection`, `true_approve`—excluding infrastructure, schema, and fence errors)
- **Ground-Truth Adjudication (`awty adjudicate`)** — Non-destructively classifies contested `false_rejection` / `false_miss` cases as `genuine_defect` (hidden-grader-blind bug: reclassifies FP -> TP and `unnecessary_rejection` -> `verifier_rejected`), `contrived_nitpick`, `spec_ambiguity`, or `grader_bug`, reporting **Raw (Automated)** and **Adjudicated** calibration side by side
- **False-Rejection Tax** & **Regressed-on-Retry**
- **True Repair Rate** (counted only when Attempt 1 actually failed and a subsequent retry was certified)
- **Consistency (`Pass^k`)** requiring full task coverage by default (`min_k >= 2`, eliminating selection bias) or explicit `--consistency-k` with task coverage reported alongside, plus **Median / p95 Latency**, **Mean Tokens**, **Prompt-Cache Hit Rate**, and **Cost per Certified Task**

## License

MIT
