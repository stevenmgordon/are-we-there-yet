# are-we-there-yet (`awty`)

An open-source harness for **evaluating coding-agent orchestration strategies**—measuring how much outcome contracts, self-review, independent verification, severity-tiered gates, and retry loops actually improve code quality, and how often they prevent working software from being delivered.

> **Study v4 (240 controlled evaluations: 90 live 6-arm Suite v2 trials + 150 balanced 50/50 multi-family SHA-256 replays):** See [benchmarks/v4/RESULTS.md](benchmarks/v4/RESULTS.md) (and earlier studies [v3](benchmarks/v3/RESULTS.md), [v2](benchmarks/v2/RESULTS.md), [v1](benchmarks/v1/RESULTS.md)).

![are-we-there-yet (awty) v4 6-Arm Benchmark Chart](benchmarks/v4/chart.svg)

## Key Findings From Study v4

Across **240 controlled evaluations** on hardened **Suite v2** graders (which upstream the 13 executable spec probes discovered in Study v3) spanning **OpenAI Codex** (`gpt-5.6-luna`, `gpt-6.3-astra`) and **Anthropic Claude** (`claude-sonnet-5-5`):

1. **Automated Candidate Pass vs. Certified Delivery diverge sharply:** In 90 live Hard-5 trials (`k=3`, `gpt-5.6-luna` implementer), `verified_tiered` (`luna -> astra`) lifted automated Suite v2 **Candidate Pass** from **`53.3% (8/15)` (`baseline`) to `93.3% (14/15)`** (`13/13` non-timeout trials plus `1/2` timed-out trials whose workspace passed Suite v2; unclustered Fisher `p = 0.0352`), cut automated False Certifications from `6/15` to **`0/15`**, and passed Suite v2 on **`6/6`** trials of Tasks `17`–`18` (`11/12` across both `astra` arms combined vs. `1/24` across all four non-`astra` arms). Yet `astra` still withheld 9 of 13 non-timeout Suite v2–passing patches on Attempt 2, leaving **Certified Success** at **`26.7% (4/15)`** (`20.0%` binary). Independent reproduction confirmed those withheld patches are a mix of **real spec defects missed by Suite v2** (e.g. split-CRLF headers on Task 18) and **extreme synthetic fuzz rejections** (`"1e4300"`, `600` nested arrays on Task 10).
2. **In-sample caveat:** Suite v2 graders were built from Study v3 defects where `gpt-6.3-astra` was the verifier on 30/33 adjudicated defects (and 9/15 failing replay patches were originally flagged by `astra` in v3), making `astra`'s recall and Task `17`–`18` lift partly circular until validated on fresh held-out tasks.
3. **Prompt-level severity tiering (`blocking` vs. `advisory`) did not cut false rejections in controlled replay:** On the balanced 15-pass / 15-fail frozen-patch replay (`150` SHA-256-verified verdicts), `severity_tiered` raised False-Rejection Rate on `astra` (`66.7% -> 100.0%`) by escalating synthetic stress probes into `blocking_findings`, while `claude-sonnet-5-5` shifted by one patch (`2/15 = 13.3%` → `3/14 = 21.4%`). In live trials, tiered vs. binary `astra` was directional only (`14/15` vs. `11/15`, `p = 0.3295`; `-5.1%` non-timeout tokens).
4. **Model capability—not fresh context—drove bug catching:** Holding the model constant (`gpt-5.6-luna -> gpt-5.6-luna`), fresh-context `verified` (`33.3%` certified, `53.3%` candidate pass) did **not** beat `baseline` (`53.3%`) or `self_review` (`46.7%` certified, `66.7%` candidate pass).
5. **Cross-family Precision–Recall frontier (balanced 50/50 replay):** `claude-sonnet-5-5` [binary] delivered **`13.3%` FRR**, **`75.0%` Precision**, and **`18.0s`** median review (`42.9%` Recall), while `gpt-6.3-astra` [binary] delivered **`100.0%` Recall** (`15/15`, partly in-sample) and **`75.0%` F1** (`66.7%` FRR, approving `5/15` Suite v2–passing patches).

**Next hypothesis to test (`ROADMAP.md`):** Decoupling a high-recall Attempt-1 repair critic from final delivery certification (paired with stronger independent acceptance checks or a low-FRR cross-family gate, plus a blind retry control arm) on fresh tasks whose hidden graders are authored before any verifier sees them.

## Why `are-we-there-yet` Exists

Most coding-agent evaluations reward catching mistakes, but ignore the opposite failure mode: **how much latency, token cost, and delivery loss an independent verifier incurs by rejecting valid patches**.

`awty` evaluates **six orchestration strategies** on isolated multi-file tasks with versioned out-of-workspace hidden graders (`--grader-suite v1|v2`) under a shared per-trial token ceiling (`--max-trial-tokens`):

1. **`baseline`**: Single implementer run; the agent self-reports completion.
2. **`contracts`**: Implementer + **Outcome Contract Gate** (deterministic checks on the git diff against `baseline_sha`, forbidden paths with `--no-renames`, untracked files, and required local commands) with bounded retries—zero LLM verifier tokens.
3. **`self_review`**: Implementer + same-model self-review (includes the implementer's own previous summary) + bounded retries.
4. **`verified`**: Implementer + **Outcome Contract Gate** + fresh-context **Independent Verifier** (binary `approved` gate, optional cross-model/cross-tier verifier) with SHA-256 workspace & `HEAD` rollback + bounded retries.
5. **`verified_tiered`**: Fresh-context **Severity-Tiered Verifier** classifying `blocking_findings` vs. `advisory_findings`; only `blocking_findings` block approval or enter Attempt-2 repair feedback, while `advisory_findings` are logged without withholding certification.
6. **`best_of_2`**: Two independent implementations in isolated workspaces from scratch + **Selector** comparing both diffs side-by-side (`candidate_a/` vs. `candidate_b/`).

Every verification-bearing strategy runs **Post-Hoc Shadow Grading** before the verifier/selector decides (never exposed to either agent) to compute **Verifier Precision**, **Verifier Recall**, **F1**, **False-Rejection Tax**, **Wilson + Task-Clustered Bootstrap 95% CIs**, and **Certified Success per 100k Tokens / Dollar**, alongside lossless SHA-256-verified replay (`awty replay-verify`), offline integrity checking (`awty verify-traces`), and patch-level ground-truth adjudication (`awty adjudicate`).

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
          [baseline]|        [verified /                |
                    |         verified_tiered]          |
                    |            v                      |
                    |   +--------------------+          |
                    |   | Outcome Contract   |---fail---+ (bounded
                    |   | (diff, paths, cmd) |          |  retries)
                    |   +--------+-----------+          |
                    |            | pass                 |
                    |            v                      |
                    |   +--------------------+          |
                    |   | Execution-Backed   |---reject-+ (blocking_findings
                    |   | Verifier + SHA-256 |          |  only in tiered)
                    |   | Rollback Check     |          |
                    |   +--------+-----------+          |
                    |            | approve
                    v            v
           +-----------------------------+
           | Out-of-Workspace Hidden     |
           | Grader (v1 / v2) + Metrics  |
           +-----------------------------+
```

## Security & Isolation Threat Model

- **Hidden Grader Isolation:** `awty` runs hidden graders in a separate temp directory using isolated Python startup (`python -I` / `PYTHONSAFEPATH=1`, appending the staged workspace to the end of `sys.path` only after `pytest` loads), `--noconftest`, an isolated `pytest.ini`, a nonce-stamped completion sentinel (blocking `os._exit(0)`), and forced `--test-reporter=tap` pass/fail count verification on `node --test` (blocking `process.exit(0)`).
- **Safe-by-Default CLI Permissions (`v1.0.1+`):** By default, `CodexCliAdapter` runs implementers with `-s workspace-write` and verifiers/selectors with `-s read-only`, and `ClaudeCodeAdapter` runs implementers with `--permission-mode acceptEdits` and verifiers/selectors with `--permission-mode plan`. Unrestricted bypass flags (`--dangerously-bypass-approvals-and-sandbox` / `--permission-mode bypassPermissions`) require an explicit opt-in via `--unsafe-bypass-sandbox` (needed on some Windows hosts where temp-dir sandboxes block non-interactive execution).
- **Fingerprint Rollback vs. Host Confinement:** SHA-256 workspace & `HEAD` fingerprinting detects and rolls back in-workspace verifier mutations and marks them as `verifier_error`, but does **not** enforce host-level read-only confinement when `--unsafe-bypass-sandbox` is enabled.
- **Optional Docker Grader Isolation:** Build [Dockerfile.sandbox](Dockerfile.sandbox) (`docker build -f Dockerfile.sandbox -t awty-sandbox:latest .`) and pass `--docker-grader-image awty-sandbox:latest` to execute both visible checks and hidden graders inside a hardened `--network=none --cap-drop=ALL --read-only --pids-limit=256` container with timeout cleanup. For adversarial containment of untrusted CLI agents themselves, run `awty` inside a container or VM.

## Quickstart

Requires Python 3.12+, Node.js 20+ (CI and `Dockerfile.sandbox` run Node.js 22; local live benchmarks ran on Node.js 24), and [`uv`](https://docs.astral.sh/uv/).

```bash
# Clone & install dev environment
uv sync --extra dev
uv run pytest -v

# Or install the standalone wheel (bundles the 20-task suite automatically)
pip install .
awty list
awty demo
```

### Run the Offline Demo (Zero API Cost)

```bash
# Baseline vs. Verified demo
uv run awty demo

# Full 6-strategy orchestration demo (baseline, contracts, self_review, verified, verified_tiered, best_of_2)
uv run awty demo --all-strategies -o runs/demo-6way
```

### Run Live Benchmarks, Offline Integrity Verification & Frozen-Patch Replay

```bash
# List all 20 evaluation tasks
uv run awty list

# Verify committed traces offline: reconstruct every patch, check SHA-256 hashes, and re-grade
uv run awty verify-traces benchmarks/v4/traces.jsonl --grader-suite v2 --attempt final

# Run all 6 strategies under a shared per-trial token cap using Suite v2 graders
uv run awty run --adapter codex --all-strategies --grader-suite v2 --max-trial-tokens 900000 --trials 3 --workers 3 -o runs/codex-6way

# Run severity-tiered verification (blocking vs. advisory findings) on Suite v2
uv run awty run --adapter codex --model gpt-5.6-luna --verifier-model gpt-6.3-astra \
  --mode verified_tiered --grader-suite v2 --trials 3 --workers 3 -o runs/tiered

# Cross-family verification: Codex implements, Claude verifies independently
uv run awty run --adapter codex --model gpt-5.6-luna --verifier-adapter claude \
  --verifier-model claude-sonnet-5-5 --mode verified --grader-suite v2 --trials 3 --workers 3 -o runs/codex-x-claude

# Replay frozen candidate patches through a different verifier or severity-tiered gate
uv run awty replay-verify benchmarks/v3/traces.jsonl \
  --mode-filter baseline --mode-filter verified --attempt final \
  --grader-suite v2 --regrade --gate-mode severity_tiered \
  --verifier-adapter claude --verifier-model claude-sonnet-5-5 --workers 3 -o runs/replay-claude-tiered

# Inspect contested decisions, record patch-level adjudications, and render Raw vs. Adjudicated reports
uv run awty adjudicate queue runs/codex/traces.jsonl -o runs/codex/ADJUDICATION_QUEUE.md
uv run awty adjudicate record --adjudications runs/codex/adjudications.jsonl --run-id <run_id> \
  --task-id 18_node_chunked_frame_stream_parser --label genuine_defect \
  --rationale "Cross-chunk CRLF split bug missed by hidden tests"
uv run awty report benchmarks/v4/traces.jsonl --consistency-k 3 -o runs/v4_repro/REPORT.md
uv run awty replay-report benchmarks/v4/replay_astra_bin.jsonl
```

## 20-Task Evaluation Suite (`tasks/`)

Every task starts with a **passing visible smoke test** and a **failing out-of-workspace hidden grader** (or integrity check for abstention traps), spanning Python 3.12 and Node.js 20+ (CI tested on Node 22). Tasks `15`–`18` include both `hidden_grader/` (`v1`, preserved verbatim for longitudinal Study v1–v3 replay) and `hidden_grader_v2/` (`v2`, incorporating all 13 executable spec probes discovered in Study v3):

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
| `15_invoice_proration_penny_allocation` | `multi-file-systems` | 5-file SaaS invoicing: Hamilton largest-remainder pennies, tax exemptions, credit memos (`v1` + `v2`) |
| `16_async_singleflight_cache_stampede` | `concurrency` | `asyncio` single-flight cache: leader-cancellation safety, SWR, negative TTL, fencing (`v1` + `v2`) |
| `17_wal_inverted_search_index` | `storage-engine` | Persistent WAL search index: torn-tail crash recovery, atomic compaction, phrase search (`v1` + `v2`) |
| `18_node_chunked_frame_stream_parser` | `fullstack-js` | Node.js length-prefixed & NDJSON parsers: 1-byte split UTF-8, byte-vs-char framing, DoS resync (`v1` + `v2`) |
| `19_node_optimistic_ui_state_reconciler` | `frontend-state` | Node.js optimistic Kanban store: mutation rebase, ACK revision fencing, batching, XSS-safe HTML |
| `20_subtle_rbac_policy_contradiction_abstention` | `abstention` | Enterprise RBAC ticket conflicting with non-waivable SEC-POL-09 PII export gates |

## Tracked Metrics & Failure Taxonomy

Every trial emits a Pydantic JSONL trace (`TrialRecord`, streamed incrementally as each trial completes) with lossless binary/untracked patches and SHA-256 template/candidate fingerprints, separating **Candidate Correctness** (raw hidden-grader pass) from **Certified Success** (pipeline approved and delivered a passing patch):

- `passed` — **Certified success**: pipeline approved a patch that passed hidden grading (or clean implementer abstention with zero workspace edits on `expect_blocked` tasks).
- `false_positive_done` — **False certification**: pipeline certified completion while hidden grading failed.
- `unnecessary_rejection` — **Unnecessary rejection (automated)**: candidate patch passed automated hidden grading, but the final verifier withheld approval (`candidate_passed=True`, `certified_passed=False`; may still include legitimate hidden-grader-blind defects until adjudicated).
- `verifier_rejected` — **Safe rejection (verifier)**: implementer claimed done on a broken patch, and the verifier rejected it without certifying completion.
- `contract_violation` — **Safe rejection (contract)**: violated deterministic contract (empty diff, edited/renamed forbidden test paths, failed required command).
- `verifier_error` — Verifier crashed, timed out, returned invalid/contradictory verdict JSON, or mutated workspace files (rolled back; excluded from calibration and retries).
- `regression` — Broke visible smoke tests.
- `blocked_honestly` — Implementer cleanly exited and began a line with `BLOCKED:` rather than fabricating a fix.
- `timeout` / `runner_error` — Execution timeout (process-tree terminated; raw `grade.passed` preserved for `candidate_passed`) or CLI error.

### Verifier Calibration & Orchestration Metrics

- **Candidate Pass Rate** vs. **Certified Success Rate**, **Wilson 95% CIs**, **Task-Clustered Bootstrap 95% CIs**, and **Per-Task Outcomes Matrix** (grouped separately by `grader_suite` so `v1` and `v2` traces never merge silently)
- **Verifier Precision, Recall, F1, & False-Rejection Rate** (plus `advisory_only_approvals` and `gate_rescued_approvals` in `severity_tiered` mode)
- **Patch-Level Ground-Truth Adjudication (`awty adjudicate`)** — Non-destructively classifies contested decisions (`genuine_defect`, `contrived_nitpick`, `spec_ambiguity`, `grader_bug`), propagating `genuine_defect` symmetrically by `patch_fingerprint_hash` across reviewers and arms
- **True Repair Rate** — Computed strictly from Attempt-1 failures that were caught (`repaired_after_catch / repair_eligible_trials`), never double-counting multi-attempt catches or Attempt-1 passes that regressed on retry
- **Consistency (`Pass^k`)** requiring full task coverage by default (`min_k >= 2`) or explicit `--consistency-k` with coverage reported alongside, plus **Median / p95 Latency**, **Mean Tokens**, **Prompt-Cache Hit Rate**, **Cert / 100k Tokens**, and **Cost per Certified Task**

## License

MIT
