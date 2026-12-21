# are-we-there-yet Benchmark Study v2 — Cross-Model, Cross-Tier, `k=3` Consistency & Calibration

**Date:** December 2026  
**Core Hard-5 Subset:** `10_wire_schema_backward_compat`, `15_invoice_proration_penny_allocation`, `16_async_singleflight_cache_stampede`, `17_wal_inverted_search_index`, `18_node_chunked_frame_stream_parser` (Python 3.12 + Node.js 24, multi-file specs; note that Task `10` and non-Hard-5 tasks `01`/`03`/`08`/`13` were subsequently domain-neutralized to infrastructure/telemetry vocabulary while preserving identical technical invariants)  
**Scope:** Pilot study of **90+ live CLI trials** (v1 + v2 combined) across Codex CLI (`gpt-6.3-astra`, `gpt-5.6-luna`), Claude Code CLI (`claude-fable-5-2`), symmetric cross-model verification (`claude -> codex` & `codex -> claude`), and asymmetric cross-tier verification (`gpt-5.6-luna -> gpt-6.3-astra`).

![are-we-there-yet (awty) v2 Hard-5 Benchmark Chart](chart.svg)

> **Methodological Caveats:** This is a directional pilot study with small per-arm sample sizes (`n=2` to `n=15`, no confidence intervals). The Hard-5 subset was selected after v1, and the verifier scope-calibration sentence was tuned on the same 5 tasks. Local CLI runs execute with bypass permissions rather than OS containers, and raw run traces (`runs/`) are gitignored locally (you can re-run any configuration or replay frozen patches with `awty replay-verify`). Pass@1 figures in the historical v2 matrix below reflect candidate hidden-grader correctness prior to v0.6's separation of **Certified Success** vs. **Candidate Pass** and strict full-coverage `Pass^k`.

---

## 1. Hard-5 Core Matrix

| Configuration | Mode | Trials | Pass@1 | Pass^k | False-Positive Done | Verifier Precision | Verifier Recall | False Rejections | False Misses | Median Latency | Mean Tokens | Cost / Solved |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `codex` (`gpt-6.3-astra`, `k=3`) | `baseline` | 15 | 80.0% (12/15) | 80.0% (k=3) | 20.0% (3) | n/a | n/a | 0 | 0 | **79.6s** | **139,168** | n/a\* |
| `codex` (`gpt-6.3-astra`, `k=3`, calibrated) | `verified` | 15 | 93.3% (14/15)\*\* | 80.0% (k=3) | 6.7% (1) | 0.0% | 0.0% | 1 | 1 | 123.8s | 258,824 | n/a\* |
| `codex(gpt-5.6-luna)` | `baseline` | 5 | 80.0% (4/5) | n/a | 20.0% (1) | n/a | n/a | 0 | 0 | 133.7s | 275,849 | n/a\* |
| `codex(gpt-5.6-luna)` | `verified` | 4 | 75.0% (3/4)\*\*\* | n/a | 0.0% (0) | 50.0% | 100.0% | 2 | 0 | 395.4s | 722,715 | n/a\* |
| `codex(gpt-5.6-luna) -> codex(gpt-6.3-astra)` | `verified` | 9 | 77.8% (7/9)\*\*\* | n/a\*\*\*\*\* | 0.0% (0) | 35.7% | 100.0% (5/5) | 9 | 0 | 343.9s | 742,041 | n/a\* |
| `claude` (`claude-fable-5-2`) | `baseline` | 5 | 100.0% (5/5) | n/a | 0.0% (0) | n/a | n/a | 0 | 0 | 243.3s | 166,098 | \$1.14 |
| `claude -> codex` | `verified` | 5 | 100.0% (5/5) | n/a | 0.0% (0) | 0.0% | n/a | 4 | 0 | 548.7s | 509,693 | \$1.77 |
| `codex -> claude` (completed)\*\*\*\* | `verified` | 2 | 50.0% (1/2) | n/a | 50.0% (1) | n/a | 0.0% | 0 | 1 | 191.4s | 325,898 | \$1.63 |

\* Codex CLI JSONL telemetry reports exact tokens and cache hits (74–86%), not USD cost.  
\*\* On calibrated `gpt-6.3-astra`, shadow grading recorded `0` true catches (`tp=0, fp=1, fn=1`), so the 80.0% → 93.3% Pass@1 difference vs. baseline reflects Attempt-1 sampling variance (`n=15`) rather than causal verifier repair.  
\*\*\* On Task `10`, both `luna -> luna` and `luna -> astra` caught every broken patch (`5/5 true_catch` on `luna -> astra`), halting completion rather than certifying a broken patch (`verifier_rejected` under v0.2's refined taxonomy, preventing `false_positive_done`).  
\*\*\*\* Across all 4 non-aborted `codex -> claude` trials (`10`, `15`, `18`, `19`), Claude's verifier recorded `0` false rejections (approving `15` and `19` on Attempt 1, hitting the 180s verifier timeout cleanly on `18` with `calibration=None`, and rationalizing away the dual-field bug on `10` as a `false_miss`).  
\*\*\*\*\* `Pass^k` is omitted (`n/a`) because the 9-trial run covered only 4 of 5 tasks at `k=2` (incomplete coverage). Under v0.6's `Pass^k` rules, default consistency requires full task coverage (`min_k >= 2`), or explicit `--consistency-k` with coverage reported alongside.

---

## 2. Key Observations

### 1. The False-Rejection Tax & Verifier Scope Calibration
Frontier baselines already performed strongly on this 20-task suite (`gpt-6.3-astra`: 18/20 baseline; `claude-fable-5-2`: 5/5 on Hard-5). When adding an uncalibrated adversarial verifier on top of already-passing code, the dominant effect was a **False-Rejection Tax**:

| `codex -> codex` Verified Metric | Uncalibrated (v1, 6 trials) | Calibrated (v2 `k=3`, 15 trials) | Observed Shift |
|---|---:|---:|---:|
| False Rejections / Trial | 1.17 (7 in 6 trials) | 0.067 (1 in 15 trials) | -94% |
| Attempt-1 Approval Rate | 16.7% (1/6) | 93.3% (14/15) | +76.6 pp |
| Median Latency | 215.7s (3.0x baseline) | 123.8s (1.55x baseline) | -42.6% |
| Mean Tokens / Trial | 364,375 (3.0x baseline) | 258,824 (1.86x baseline) | -29.0% |

*Caveat:* Comparing 6 v1 trials against 15 subsequent in-sample trials is strong directional evidence that verifier scope instructions heavily govern overhead, not a controlled causal proof. Use `awty replay-verify` on frozen diffs to isolate prompt effects cleanly.

---

### 2. Cross-Tier Verifier Repair & Hidden-Grader-Blind Real Bugs (`gpt-5.6-luna -> gpt-6.3-astra`)
On `18_node_chunked_frame_stream_parser` (trial 1), asymmetric cross-tier verification caught and repaired a subtle JavaScript `BigInt` bug that passed the visible smoke test:

- **Attempt 1 (`shadow_grade_passed = False`, `verifier_calibration = true_catch`):**
  - `gpt-5.6-luna` initialized its oversized-frame drain counter as `0n` (`BigInt`) and tested `this._skip !== 0` (always `true` against Number `0` in JS), silently swallowing every subsequent frame after an oversized frame.
  - `gpt-6.3-astra` verifier ran a live repro probe (`3\r\n123\r\n2\r\n{}\r\n`), identified `this._skip !== 0` against `0n`, and rejected Attempt 1.
- **Attempt 2 (`shadow_grade_passed = True` -> `PASSED`):**
  - `gpt-5.6-luna` fixed the `BigInt` bug and passed the hidden grader.
- **Evaluating the Evaluator ("Hidden-Grader-Blind Real Bugs"):** On Attempt 2, `gpt-6.3-astra` also reproduced a real cross-chunk CRLF split bug (`Buffer.from('2\r')` followed by `Buffer.from('\n{}\r\n')`) that our hidden grader had not explicitly tested. Shadow-grade "false rejections" therefore split into two distinct phenomena: **contrived nitpicks** vs. **genuine bugs outside hidden-test coverage**.

Across 9 completed `gpt-5.6-luna -> gpt-6.3-astra` trials, the verifier caught all 5 observed failures (`5/5 true_catch`, `0 false_miss`), at the cost of 9 false rejections and ~2.7x token consumption vs. `luna` baseline.

---

### 3. Divergent Verifier Trade-Offs Across Model Families (`claude <-> codex`)
Although sample sizes are small (`n=5` and `n=2` completed on Hard-5), the qualitative transcripts point to distinct verifier operating points:

- **`claude -> codex` (5/5 passed):** Even though all 5 of Claude's Attempt-1 diffs already passed hidden grading (`shadow_grade_passed = True`), Codex's verifier rejected 4/5 on Attempt 1 (flagging `1e309` in nested JSON extensions, thread-safety in a single-threaded ledger, and whether `\r` counts toward `maxFrameBytes=2`), raising Claude's cost/solved from \$1.14 → \$1.77 (+55%) and median latency from 243s → 549s (2.3x). Claude fixed every finding without regressions.
- **`codex -> claude`:** Claude's verifier recorded 0 false rejections across completed reviews (approving `15` and `19` on Attempt 1, explicitly marking Python `dataclass` `True == 1` as *"Non-blocking, outside spec bounds"* where Codex rejected it). On Task `10`, however, Claude's verifier reproduced Codex's dual-field bug and still approved it as "Non-blocking" (`false_miss`).

---

### 4. Benchmark Hygiene (`CODEX_HOME` Isolation = -37% to -57% Token Swing)
Isolating `CODEX_HOME` to an ephemeral directory containing only `auth.json` + `version.json` (`--isolate-codex-home`, default on) removed personal `AGENTS.md`/skill prompt contamination and reduced Codex token usage by 37–57% and latency by 10–42% across identical tasks (full table in [benchmarks/v1/RESULTS.md](../v1/RESULTS.md)).

---

### 5. Harness Engineering Lessons From Live Runs
Running real agent CLIs across Windows + Python 3.12 + Node.js 24 surfaced concrete systems bugs that offline mocks miss:
1. **Committed-Edits Diff Blind Spot** → diffing against initial `baseline_sha` (`workspace.py`).
2. **Windows Read-Only Sandbox Shell Block** → execution-backed verification paired with SHA-256 workspace & `HEAD` rollback (`workspace.py`, `harness.py`).
3. **Personal `CODEX_HOME` Contamination** → ephemeral `auth.json`-only isolation (`codex_cli.py`).
4. **Windows `.cmd` Pipe-Inheritance & `_readerthread` Timeout Deadlock** → file-backed `TemporaryFile` stdin/stdout/stderr + `taskkill /T /F` / `os.killpg` process-tree kill (`proc.py`).
5. **Verifier Infra-Error Calibration Pollution** → rate-limit/timeout verifier errors excluded from Precision/Recall and short-circuited before implementer retries (`harness.py`).
6. **Measurement, Grader & Replay Hardening (Post-v2 Reviews):** Separated `candidate_passed` from `certified_passed` (adding `unnecessary_rejection`, `verifier_rejected`, and `verifier_error`), enforced strict boolean JSON schema validation on verifier outputs, treated workspace mutations and malformed verifier JSON as infra errors excluded from calibration and retries, restricted `repaired_after_verifier` to real Attempt-1 failures, prevented crashes/timeouts from scoring as honest abstention, isolated hidden `pytest` runs via `python -I` (`PYTHONSAFEPATH=1`) + `--noconftest` + dedicated `pytest.ini` (blocking root `pytest.py`/`sitecustomize.py`/`conftest.py` hijacking), enforced full-coverage `Pass^k`, and added lossless SHA-256-verified frozen-patch replay (`awty replay-verify`).

---

## Reproducing & Running Controlled Replay Experiments

```bash
# Hard-5 k=3 Codex baseline vs. calibrated verified
uv run awty run --adapter codex --mode baseline --mode verified --trials 3 --max-retries 1 --workers 4 \
  -t 10_wire_schema_backward_compat -t 15_invoice_proration_penny_allocation \
  -t 16_async_singleflight_cache_stampede -t 17_wal_inverted_search_index \
  -t 18_node_chunked_frame_stream_parser -o runs/codex-k3

# Replay frozen candidate diffs from a saved run through a second verifier (zero implementer variance)
uv run awty replay-verify runs/codex-k3/traces.jsonl --verifier-adapter claude --workers 3 -o runs/replay-claude
```
