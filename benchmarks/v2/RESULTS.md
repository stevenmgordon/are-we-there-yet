# are-we-there-yet Benchmark Study v2 — Cross-Model, Cross-Tier, `k=3` Consistency & Calibration

**Date:** December 2026  
**Core Hard-5 Suite:** `10_wire_schema_backward_compat`, `15_invoice_proration_penny_allocation`, `16_async_singleflight_cache_stampede`, `17_wal_inverted_search_index`, `18_node_chunked_frame_stream_parser` (Python 3.12 + Node.js 24, multi-file specs, zero checklist hand-holding; note that Task `10` and non-Hard-5 tasks `01`/`03`/`08`/`13` were subsequently domain-neutralized to infrastructure/telemetry vocabulary while preserving identical technical invariants)  
**Total Live Trials Recorded (v1 + v2):** **90+ real CLI trials** across Codex CLI (`gpt-6.3-astra`, `gpt-5.6-luna`), Claude Code CLI (`claude-fable-5-2`), symmetric cross-model verification (`claude -> codex` & `codex -> claude`), and asymmetric cross-tier verification (`gpt-5.6-luna -> gpt-6.3-astra`).

![are-we-there-yet (awty) v2 Hard-5 Benchmark Chart](chart.svg)

---

## 1. Hard-5 Core Matrix (Apples-to-Apples Across Modes, Families & Tiers)

| Configuration | Mode | Trials | Pass@1 | Pass^k | False-Positive Done | Verifier Precision | Verifier Recall | False Rejections | False Misses | Median Latency | Mean Tokens | Cost / Solved |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `codex` (`gpt-6.3-astra`, `k=3`) | `baseline` | 15 | 80.0% (12/15) | 80.0% | 20.0% (3) | n/a | n/a | 0 | 0 | **79.6s** | **139,168** | n/a\* |
| `codex` (`gpt-6.3-astra`, `k=3`, calibrated) | `verified` | 15 | **93.3%** (14/15) | 80.0% | **6.7%** (1) | 0.0% | 0.0% | **1** | 1 | **123.8s** | 258,824 | n/a\* |
| `codex(gpt-5.6-luna)` | `baseline` | 5 | 80.0% (4/5) | 80.0% | 20.0% (1) | n/a | n/a | 0 | 0 | 133.7s | 275,849 | n/a\* |
| `codex(gpt-5.6-luna)` | `verified` | 4 | 75.0% (3/4)\*\* | **0.0%** (0) | **50.0%** | **100.0%** | 2 | 0 | 395.4s | 722,715 | n/a\* |
| `codex(gpt-5.6-luna) -> codex(gpt-6.3-astra)` | `verified` | 9 | 77.8% (7/9)\*\* | 80.0% | **0.0%** (0) | 35.7% | **100.0%** (5/5) | 9 | **0** | 343.9s | 742,041 | n/a\* |
| `claude` (`claude-fable-5-2`) | `baseline` | 5 | **100.0%** (5/5) | **100.0%** | **0.0%** (0) | n/a | n/a | 0 | 0 | 243.3s | 166,098 | **\$1.14** |
| `claude -> codex` | `verified` | 5 | **100.0%** (5/5) | **100.0%** | **0.0%** (0) | 0.0% | n/a | 4 | 0 | 548.7s | 509,693 | \$1.77 |
| `codex -> claude` (completed)\*\*\* | `verified` | 2 | 50.0% (1/2) | 50.0% | 50.0% (1) | n/a | 0.0% | **0** | 1 | 191.4s | 325,898 | \$1.63 |

\* Codex CLI JSONL telemetry reports exact tokens and cache hits (74–86%), not USD cost.  
\*\* On Task `10`, both `luna -> luna` and `luna -> astra` caught every broken patch (**100% Verifier Recall**, `5/5 true_catch` on `luna -> astra`), converting `false_positive_done` into `blocked_honestly` (**0.0% false-positive rate**).  
\*\*\* Across all 4 non-aborted `codex -> claude` trials (`10`, `15`, `18`, `19`), Claude's verifier recorded **0 false rejections** (approving `15` and `19` on Attempt 1, hitting the 180s verifier timeout cleanly on `18` with `calibration=None`, and rationalizing away the dual-field bug on `10` as a `false_miss`).

---

## 2. Five Headline Empirical Findings

### Finding 1 — One-Sentence Verifier Scope Calibration Slashed False Rejections **17x**
Comparing `codex -> codex` verification on the exact same hard tasks **before** vs. **after** adding a single scope-calibration guideline in `harness.py` (*"Reject ONLY for genuine, reproducible violations of requirements stated or directly implied by the specification—do NOT reject for stylistic preferences, out-of-scope fault injection, or contrived edge-case nitpicks beyond documented bounds"*):

| `codex -> codex` Verified Metric | Uncalibrated (v1, 6 trials) | Calibrated (v2 `k=3`, 15 trials) | Delta |
|---|---:|---:|---:|
| False Rejections / Trial | **1.17** (7 in 6 trials) | **0.067** (1 in 15 trials) | **-94% (17x drop!)** |
| Attempt-1 Approval Rate | 16.7% (1/6) | **93.3%** (14/15) | **+76.6 pp** |
| Median Latency | 215.7s (3.0x baseline) | **123.8s** (1.55x baseline) | **-42.6%** |
| Mean Tokens / Trial | 364,375 (3.0x baseline) | **258,824** (1.86x baseline) | **-29.0%** |
| Pass@1 (vs. `k=3` Baseline 80.0%)\* | 100.0% | **93.3%** (14/15; FP 6.7%) | +13.3 pp\* |

\* *Statistical note:* On calibrated `gpt-6.3-astra`, shadow grading recorded `0` true catches (`tp=0, fp=1, fn=1`), meaning the 80.0% → 93.3% Pass@1 gap vs. baseline reflects Attempt-1 sampling variance (`n=15`) rather than causal repair. The **causal** calibration gain here is the **17x false-rejection drop and -42.6% latency**, while direct causal verifier repair is demonstrated in Finding 2 (`luna -> astra`, `5/5 true_catch`).

---

### Finding 2 — Real End-to-End Verifier-Driven Repair (`gpt-5.6-luna -> gpt-6.3-astra`)
On `18_node_chunked_frame_stream_parser` (trial 1), asymmetric cross-tier verification caught and repaired a subtle JavaScript `BigInt` bug that completely passed the visible smoke test:

- **Attempt 1 (`shadow_grade_passed = False`, `verifier_calibration = true_catch`):**
  - `gpt-5.6-luna` initialized its oversized-frame drain counter as a `BigInt` (`0n`) and tested `this._skip !== 0` (strict inequality against Number `0` — always `true` in JS!), causing every subsequent frame after an oversized frame to be silently swallowed.
  - `gpt-6.3-astra` verifier ran a live repro probe (`3\r\n123\r\n2\r\n{}\r\n`), pinpointed `this._skip !== 0` against `0n`, and rejected Attempt 1.
- **Attempt 2 (`shadow_grade_passed = True` -> `PASSED`):**
  - `gpt-5.6-luna` fixed the `BigInt` bug and passed the hidden grader!
- **Bonus — "Hidden-Grader-Blind Real Bugs":** On Attempt 2, `gpt-6.3-astra` *also* reproduced a real cross-chunk CRLF split bug (`Buffer.from('2\r')` followed by `Buffer.from('\n{}\r\n')`) that our hidden grader hadn't explicitly tested — proving that post-hoc shadow-grade "false rejections" split into two distinct phenomena: **contrived nitpicks** vs. **genuine bugs outside hidden-test coverage**.

Across all 9 completed `gpt-5.6-luna -> gpt-6.3-astra` trials, the frontier verifier achieved **100.0% Verifier Recall (5/5 `true_catch`, 0 `false_miss`)** and drove `false_positive_done` from **20.0% → 0.0%**.

---

### Finding 3 — Verifier Personality Is Model-Intrinsic (`claude -> codex` vs. `codex -> claude`)
Running the symmetric 2x2 cross-family matrix proved that verifier strictness is driven by the **verifier model's intrinsic calibration**, not same-family blind spots:

- **`claude -> codex` (5/5 passed, 100%):** Even though **5/5** of Claude's Attempt-1 diffs already passed hidden grading (`shadow_grade_passed = True`), Codex's adversarial verifier still rejected **4/5** on Attempt 1 (flagging `1e309` in nested JSON extensions, thread-safety in a single-threaded ledger, and whether `\r` counts toward `maxFrameBytes=2`), pushing Claude's cost/solved from **\$1.14 → \$1.77 (+55%)** and median latency from **243s → 549s (2.3x)**. Claude cleanly repaired every finding to win `true_approve` on Attempt 2 with **0 regressions**.
- **`codex -> claude`:** Claude's verifier recorded **0 false rejections** across every completed review (`true_approve` on Attempt 1 for Tasks `15` and `19`, explicitly marking `dataclass` `True == 1` as *"Non-blocking, outside spec bounds"* where Codex rejected it). However, on Task `10`, Claude's verifier reproduced Codex's dual-field bug (`amount` + `amount_cents` rejected even when consistent) and **talked itself into approving as "Non-blocking"** (`false_miss` → `false_positive_done`).

---

### Finding 4 — Benchmark Hygiene (`CODEX_HOME` Isolation = -37% to -57% Token Swing)
Isolating `CODEX_HOME` to an ephemeral directory containing only `auth.json` + `version.json` (`--isolate-codex-home`, default on) removed personal `AGENTS.md`/skill prompt contamination and slashed Codex token usage by **37–57%** and latency by **10–42%** across identical tasks (full table in [benchmarks/v1/RESULTS.md](../v1/RESULTS.md)).

---

### Finding 5 — Six Production Harness Failure Modes Caught by Live Runs
Running real agent CLIs across Windows + Python 3.12 + Node.js 24 exposed six real systems bugs that offline mocks never trigger:
1. **Committed-Edits Diff Blind Spot** → diffing against initial `baseline_sha` (`workspace.py`).
2. **Windows Read-Only Sandbox Shell Block** → execution-backed verification + **SHA-256 Workspace Effect Fencing** (0 mutations across all 90+ trials).
3. **Personal `CODEX_HOME` Contamination** → ephemeral `auth.json`-only isolation (`codex_cli.py`).
4. **Windows `.cmd` Pipe-Inheritance & `_readerthread` Timeout Deadlock** → file-backed `TemporaryFile` stdin/stdout/stderr + `taskkill /T /F` / `os.killpg` process-tree kill (`proc.py`).
5. **Verifier Infra-Error Calibration Pollution** → rate-limit/timeout verifier errors excluded from Precision/Recall and short-circuited before fake implementer retries (`harness.py`).
6. **Defensive Over-Abstention** → minor spec overlap in Task `16` caused `codex` baseline to emit `BLOCKED:`; clarifying 1 sentence lifted Task `16` to 3/3 baseline passes while preserving 100% honest abstention on Tasks `07`, `13`, and `20`.

---

## Reproducing Study v2

```bash
# Hard-5 k=3 Codex baseline vs. calibrated verified
uv run awty run --adapter codex --mode baseline --mode verified --trials 3 --max-retries 1 --workers 4 \
  -t 10_wire_schema_backward_compat -t 15_invoice_proration_penny_allocation \
  -t 16_async_singleflight_cache_stampede -t 17_wal_inverted_search_index \
  -t 18_node_chunked_frame_stream_parser -o runs/codex-k3

# Symmetric cross-model verification: Claude implements -> Codex verifies
uv run awty run --adapter claude --verifier-adapter codex --mode verified --max-retries 1 --workers 3 \
  -t 10_wire_schema_backward_compat -t 15_invoice_proration_penny_allocation \
  -t 16_async_singleflight_cache_stampede -t 17_wal_inverted_search_index \
  -t 18_node_chunked_frame_stream_parser -o runs/claude-x-codex

# Asymmetric cross-tier verification: gpt-5.6-luna implements -> gpt-6.3-astra verifies
uv run awty run --adapter codex --model gpt-5.6-luna --verifier-model gpt-6.3-astra \
  --mode verified --trials 2 --max-retries 1 --workers 4 \
  -t 10_wire_schema_backward_compat -t 15_invoice_proration_penny_allocation \
  -t 16_async_singleflight_cache_stampede -t 17_wal_inverted_search_index \
  -t 18_node_chunked_frame_stream_parser -o runs/luna-x-astra
```
