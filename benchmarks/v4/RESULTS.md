# are-we-there-yet Benchmark Study v4 — Balanced Multi-Family Replay, De-Confounded Same-Model Verification & Severity-Tiered Gates

**Date:** December 2026  
**Release:** `v1.0.1`  
**Grader Suite:** `v2` (`hidden_grader_v2/` on Tasks `15`–`18` incorporating all 13 executable spec probes from Study v3's `audit_probes.py`, plus clarified dual-field prompt wording on Task `10`; `workspace/` templates remain byte-for-byte identical to v3 for SHA-256 replay)  
**Runtime Environment:** Local live CLI trials executed on Windows 11 with Python 3.12 and Node.js 24 (`--unsafe-bypass-sandbox` opt-in for Codex temp-dir execution); CI and `Dockerfile.sandbox` verify offline suites on Python 3.12 + Node.js 22.  
**Scope:** **240 controlled evaluations** across two experiments:
1. **Experiment 1 (Balanced 50/50 Cross-Family Frozen-Patch Replay):** **150 SHA-256-verified verdicts** replaying the exact same **30 frozen patches** (15 Suite v2–passing / 15 Suite v2–failing, extracted from Study v3 `baseline` and `verified` final attempts) across **5 verifier configurations** spanning **OpenAI Codex** (`gpt-5.6-luna`, `gpt-6.3-astra`) and **Anthropic Claude** (`claude-sonnet-5-5`) under both `binary` and `severity_tiered` gates.
2. **Experiment 2 (De-Confounded 6-Arm Live Hard-5 Study on Suite v2):** **90 live trials** (`k=3` × Hard-5, `gpt-5.6-luna` implementer, `--grader-suite v2`, `--max-trial-tokens 900000`) comparing `baseline`, `self_review` (`luna -> luna`), same-model fresh-context `verified` (`luna -> luna`), cross-tier `verified` (`luna -> astra`), cross-tier `verified_tiered` (`luna -> astra`), and cross-family `verified` (`luna -> claude-sonnet-5-5`).

![are-we-there-yet (awty) v4 6-Arm Benchmark Chart](chart.svg)

> **Important Circularity & Scope Disclosure:**
> - **Suite v2 graders are partly in-sample for `gpt-6.3-astra`:** The 13 new probes in `hidden_grader_v2/` (Tasks `15`–`18`) were derived from Study v3 defects, where `gpt-6.3-astra` was the verifier on 30 of the 33 adjudicated genuine defects. In Experiment 1, **9 of the 15 Suite v2–failing patches** were patches `astra` had already flagged in Study v3 (the remaining 6 are Task 10 failures). Consequently, `astra`'s 100% replay recall and Task `17`–`18` repair advantage are **partly circular / in-sample** and should be validated next on fresh tasks whose hidden graders are authored before any verifier sees them.
> - **Three distinct correctness tiers:** Throughout this report we distinguish **(1) Passed automated Suite v2 grading** (`Candidate Pass`), **(2) Passed independent specification adjudication** (several Suite v2–passing Task 18 patches still contained legitimate streaming bugs missed by Suite v2), and **(3) Certified for delivery** (`Certified Success`).

> **Reproduce every table and verify SHA-256 patch integrity offline from committed artifacts (`benchmarks/v4/`):**
> ```bash
> uv run awty verify-traces benchmarks/v4/traces.jsonl --grader-suite v2 --attempt final
> uv run awty report benchmarks/v4/traces.jsonl --consistency-k 3 -o benchmarks/v4/REPORT_REPRO.md
> uv run awty replay-report benchmarks/v4/replay_luna_bin.jsonl
> uv run awty replay-report benchmarks/v4/replay_astra_bin.jsonl
> uv run awty replay-report benchmarks/v4/replay_astra_tiered.jsonl
> uv run awty replay-report benchmarks/v4/replay_claude_bin.jsonl
> uv run awty replay-report benchmarks/v4/replay_claude_tiered.jsonl
> ```

---

## Executive Summary

1. **Automated Candidate Pass and Certified Delivery diverge sharply:** Under hardened **Suite v2** graders, `verified_tiered` (`gpt-5.6-luna -> gpt-6.3-astra`) raised automated **Candidate Pass** from **`53.3% (8/15)` (`baseline`) to `93.3% (14/15)`** (**`13/13`** non-timeout trials plus `1/2` timed-out trials whose workspace passed Suite v2; Fisher exact `p = 0.0352` vs. `baseline` and `verified (luna -> luna)`, treating trials as independent—see clustered CIs below), cut automated False Certifications from `6/15` to **`0/15`**, and passed Suite v2 on **`6/6`** trials of Tasks `17`–`18` (`11/12` across both `astra` arms combined vs. `1/24` across all four non-`astra` arms). Yet `astra` still withheld **9 of 13 non-timeout Suite v2–passing patches** on Attempt 2, leaving **Certified Success** at **`26.7% (4/15)`** (`20.0%`, `3/15` for binary `astra`). Crucially, independent spot-checking confirmed that the 9 withheld patches are **not all clean**: Task 18's withheld patches still had legitimate spec violations (e.g. split-CRLF header handling) that Suite v2 missed, whereas Task 10's withheld patches were extreme synthetic fuzz rejections (`"1e4300"`, `600` nested JSON arrays).
2. **Prompt-level severity tiering (`blocking` vs. `advisory`) did not reduce false rejections in controlled replay:** In Experiment 1 (15 Suite v2–passing / 15 Suite v2–failing patches), `severity_tiered` increased False-Rejection Rate on `gpt-6.3-astra` (`66.7% -> 100.0%`, flipping 5 Suite v2–passing patches by escalating synthetic stress probes into `blocking_findings`), while on `claude-sonnet-5-5` the shift was a single patch (`2/15 = 13.3%` → `3/14 = 21.4%`, within small-sample noise). In Experiment 2, `verified_tiered` vs. binary `verified` on `astra` showed a directional lift in automated Candidate Pass (`14/15` vs. `11/15`, Fisher `p = 0.3295`, not statistically significant on 5 task clusters) and `5.1%` fewer non-timeout tokens (`736k` vs. `776k`; `-12%` only when including `0`-token timeouts).
3. **De-confounding `self_review` vs. `verified` (`luna -> luna`) shows fresh context alone did not improve reliability:** Holding the model constant at `gpt-5.6-luna`, fresh-context `verified (luna -> luna)` (`33.3%` certified, `53.3%` candidate pass, `684k` tokens) did **not** outperform `baseline` (`53.3%` certified, `261k` tokens) or `self_review` (`46.7%` certified, `66.7%` candidate pass, `554k` tokens).
4. **Two frontier model families sit at distinct Precision–Recall operating points:** On the balanced 50/50 replay pool (`150` verdicts), `claude-sonnet-5-5` [binary] delivered the **lowest False-Rejection Rate (`13.3%`, `2/15`)**, **highest Precision (`75.0%`)**, and **fastest median review (`18.0s`)**, at `42.9%` Recall—whereas `gpt-6.3-astra` [binary] delivered **`100.0%` Recall (`15/15`, subject to the in-sample caveat above)** and **`75.0%` F1** (`66.7%` FRR, approving `5/15` Suite v2–passing patches and outperforming an always-reject policy's `66.7%` F1).

**Working design hypothesis for v1.1 / Study v5:** Rather than letting an adversarial high-recall verifier act as a binary ship gate, test a **decoupled `critic_then_gate` architecture** (using a high-recall verifier for bounded Attempt-1 critique alongside an independent acceptance suite or low-FRR cross-family gate, plus a "retry without feedback" control arm)—recognizing that simple visible smoke tests are insufficient on their own (visible smoke tests passed all 33 broken patches in v4).

---

## 1. Experiment 1: Balanced 50/50 Multi-Family Frozen-Patch Replay (`n = 150` Verdicts)

Study v3's replay pool (15 `baseline` patches) had a skewed defect base rate under adjudication, leaving `gpt-6.3-astra` rejecting `13/13` completed replays. Study v4 balances the replay pool by extracting all 30 final patches from Study v3 `baseline` + `verified` (`--mode-filter baseline --mode-filter verified --attempt final --grader-suite v2 --regrade`), which grade under automated **Suite v2** to an exact **15 Suite v2–passing / 15 Suite v2–failing (50.0% / 50.0%)** split (`150/150` SHA-256 `fingerprint_verified=True`). *In-sample note: 9 of the 15 Suite v2–failing patches were originally flagged by `gpt-6.3-astra` in Study v3 (the other 6 are Task 10 failures).*

| Verifier Configuration | Gate Mode | TP | FP | FN | TN | Infra Err | Precision | Recall | F1 | FRR (15 v2-Pass) | Advisory Approvals | Med Latency | Mean Tokens | Total Cost |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| *Reference: Always-Reject Policy* | *n/a* | *15* | *15* | *0* | *0* | *0* | *50.0%* | *100.0%* | *66.7%* | *100.0%* | *0* | *0.0s* | *0* | *n/a* |
| `codex(gpt-5.6-luna)` | `binary` | 11 | 7 | 3 | 7 | 2 | 61.1% | 78.6% | 68.8% | 50.0% | 0 | 84.9s | 155,343 | n/a\* |
| `codex(gpt-6.3-astra)` | `binary` | **15** | 10 | **0** | 5 | 0 | 60.0% | **100.0%** | **75.0%** | 66.7% | 0 | 36.6s | **92,082** | n/a\* |
| `codex(gpt-6.3-astra)` | `severity_tiered` | **15** | 15 | **0** | 0 | 0 | 50.0% | **100.0%** | 66.7% | 100.0% | 0 | 42.9s | 109,098 | n/a\* |
| `claude(claude-sonnet-5-5)` | `binary` | 6 | **2** | 8 | **13** | 1 | **75.0%** | 42.9% | 54.5% | **13.3%** | 0 | **18.0s** | 105,522 | \$2.54 |
| `claude(claude-sonnet-5-5)` | `severity_tiered` | 5 | 3 | 9 | 11 | 2 | 62.5% | 35.7% | 45.5% | 21.4% | 20 | 20.7s | 108,518 | \$2.28 |

\* Codex CLI JSONL telemetry reports exact tokens and cache hits, not USD cost.  
Note: `gate_rescued_approvals` was `0` across all 60 tiered verdicts—both models consistently respected `approved == (len(blocking_findings) == 0)`.

### Why `severity_tiered` Flipped 5 Suite v2–Passing Patches on `gpt-6.3-astra`
In `binary` mode, `gpt-6.3-astra` approved 5 of the 15 Suite v2–passing patches (`3×` Task 15, `1×` Task 16, `1×` Task 17). In `severity_tiered` mode, it rejected all 5 while placing style/refactoring suggestions in `advisory_findings` (`0` approved):
- **Task 15 (`3/3` flips):** Escalated 26–28 digit integer fuzz tests (`unit_price_cents = 10^25 + 1`, `10^28`) causing Python default 28-digit `Decimal` rounding or `decimal.InvalidOperation` into `blocking_findings`, while placing duplicate Hamilton-helper refactoring in `advisory_findings`.
- **Task 16 (`1/1` flip):** Escalated a loader that swallows `asyncio.CancelledError` and publishes stale state after final-waiter cancellation into `blocking_findings`.
- **Task 17 (`1/1` flip):** Escalated `b'[' * 10000` (`RecursionError`) and non-standard JSON `NaN` tokens in WAL recovery into `blocking_findings`, while placing quadratic vocabulary scans in `advisory_findings`.

Because the `severity_tiered` rubric instructed the verifier to mark *"reproducible violations of an explicit requirement / precision drift / crashes"* as blocking—omitting the calibrated binary warning against *"contrived edge-case nitpicks beyond documented bounds"*—`astra` treated extreme adversarial fuzz inputs as blocking defects.

---

## 2. Experiment 2: De-Confounded 6-Arm Live Hard-5 Study (`n = 90` Trials, Suite v2)

All six arms used `codex(gpt-5.6-luna)` as implementer, `--grader-suite v2`, clarified Task 10 wording, `k=3` trials per task (`15` trials per arm), `--max-retries 1`, and `--max-trial-tokens 900000` (ceiling checked between calls).

### Mode Comparison (Automated Suite v2 Ground Truth)

| Adapter / Verifier | Mode | Trials | Certified Success | 95% CI (Wilson) | Clustered 95% CI\* | Candidate Pass (Suite v2) | Pass^3 | False Cert | Unnec. Rej (Auto) | Safe Rej | Verifier Prec | Verifier Rec | False Rej | Repair Rate\*\* | Med Latency | Mean Tokens (All / Non-TO\*\*\*) | Cert / 100k Tok |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `codex(gpt-5.6-luna)` | `baseline` | 15 | **53.3% (8/15)** | [30.1%, 75.2%] | [13.3%, 93.3%] | 53.3% (8/15) | 40.0% (5/5) | 40.0% (6) | 0.0% (0) | 0.0% (0) | n/a | n/a | 0 | n/a | **140.6s** | **261k** / 280k | **0.20** |
| `codex(gpt-5.6-luna)` | `self_review` | 15 | 46.7% (7/15) | [24.8%, 69.9%] | [6.7%, 86.7%] | 66.7% (10/15) | 40.0% (5/5) | 33.3% (5) | 20.0% (3) | 0.0% (0) | 22.2% | 28.6% | 7 | 100.0% (2/2) | 253.5s | 554k / 554k | 0.08 |
| `codex(gpt-5.6-luna) -> claude(claude-sonnet-5-5)` | `verified` | 15 | 33.3% (5/15) | [15.2%, 58.3%] | [0.0%, 73.3%] | 40.0% (6/15) | 20.0% (5/5) | 53.3% (8) | **0.0% (0)** | 0.0% (0) | **50.0%** | 20.0% | **2** | 50.0% (1/2) | 185.7s | 396k / 457k | 0.08 |
| `codex(gpt-5.6-luna)` | `verified` | 15 | 33.3% (5/15) | [15.2%, 58.3%] | [6.7%, 66.7%] | 53.3% (8/15) | 20.0% (5/5) | 40.0% (6) | 13.3% (2) | 6.7% (1) | 41.7% | 45.5% | 7 | 25.0% (1/4) | 326.9s | 684k / 684k | 0.05 |
| `codex(gpt-5.6-luna) -> codex(gpt-6.3-astra)` | `verified` | 15 | 20.0% (3/15) | [7.0%, 45.2%] | [0.0%, 46.7%] | 73.3% (11/15) | 0.0% (5/5) | 6.7% (1) | 53.3% (8) | 13.3% (2) | 45.8% | 91.7% | 13 | 22.2% (2/9) | 346.1s | 724k / 776k | 0.03 |
| `codex(gpt-5.6-luna) -> codex(gpt-6.3-astra)` | `verified_tiered` | 15 | 26.7% (4/15) | [10.9%, 51.9%] | [0.0%, 60.0%] | **93.3% (14/15)** | 20.0% (5/5) | **0.0% (0)** | 60.0% (9) | 0.0% (0) | 31.8% | **100.0%** | 15 | 14.3% (1/7) | 316.9s | 638k / 736k | 0.04 |

\* **Clustered 95% CI:** Deterministic task-clustered block bootstrap (`2,000` resamples over the 5 task clusters, `seed=42`). Clustered CIs are substantially wider than naive independent-trial Wilson CIs, reflecting strong within-task correlation across `k=3` repeats.  
\*\* **Repair Rate (`v1.0.1` fix):** Counted strictly over trials where Attempt 1 failed Suite v2 and was caught (`repaired_after_catch / repair_eligible_trials`), preventing double-counting multi-attempt catches or Attempt-1 passes that regressed on retry.  
\*\*\* **Non-TO mean tokens:** Mean token spend excluding implementer-timeout trials (which record `0` tokens from killed subprocesses: 1 timeout in `baseline`, 0 in `self_review` and `verified (luna)`, 1 in `verified (astra)`, 2 in `verified_tiered (astra)`, 2 in `verified (claude)`). Excluding timeouts, `verified_tiered (astra)` used `5.1%` fewer tokens than binary `verified (astra)` (`736k` vs. `776k`). Total Claude verifier spend across all 15 `verified (claude)` trials was **\$1.46** (\$0.29 per certified pass).

### Per-Task Outcomes Matrix — `Certified / 3 (Automated Suite v2 Candidate Pass)`

| Task | `baseline` | `self_review` (`luna`) | `verified` (`claude-sonnet-5-5`) | `verified` (`luna`) | `verified` (`astra`) | `verified_tiered` (`astra`) |
|---|---:|---:|---:|---:|---:|---:|
| `10_wire_schema_backward_compat` | **3/3 (3)** | 1/3 (3) | **3/3 (3)** | 1/3 (3) | 0/3 (3) | 0/3 (3) |
| `15_invoice_proration_penny_allocation` | **3/3 (3)** | **3/3 (3)** | 2/3 (2) | 1/3 (2) | 2/3 (2) | **3/3 (3)** |
| `16_async_singleflight_cache_stampede` | 2/3 (2) | **3/3 (3)** | 0/3 (1)\* | **3/3 (3)** | 0/3 (1)\* | 1/3 (2)\* |
| `17_wal_inverted_search_index` | 0/3 (0) | 0/3 (0) | 0/3 (0) | 0/3 (0) | 1/3 (**3**) | 0/3 (**3**) |
| `18_node_chunked_frame_stream_parser` | 0/3 (0) | 0/3 (1) | 0/3 (0) | 0/3 (0) | 0/3 (**2**) | 0/3 (**3**) |

\* Includes implementer 300s timeouts on Task 16 (`baseline`: 1, `verified (astra)`: 1, `verified_tiered (astra)`: 2—one of which passed Suite v2 before timing out, `verified (claude)`: 2—one of which passed Suite v2 before timing out).

---

## 3. Deep Dive Into Key Findings

### A. Clarifying Task 10 Eliminated the Study v3 Failure Artifact
In Study v3, every single automated hidden-test failure across all 75 trials was Task 10's dual-field assertion. After adding one clarifying sentence to `tasks/10_wire_schema_backward_compat/task.toml`, **every single arm (`18/18` trials across all 6 strategies) achieved 100% Candidate Pass on Task 10.** Yet `astra` still rejected `6/6` passing Task 10 patches on Attempt 2 (`0/3` certified in both binary and tiered modes), citing Python's 4,300-digit integer-string limit (`"1e4300"`), `600` nested JSON arrays (`RecursionError`), and `"1__2.34"` underscores in `Decimal`.

### B. Automated Suite v2 Pass vs. True Spec Compliance on Tasks 17 & 18
On `17_wal_inverted_search_index` and `18_node_chunked_frame_stream_parser` under Suite v2:
- All four arms without `astra` (`baseline`, `self_review`, `verified (luna)`, `verified (claude)`) passed Suite v2 on **`1/24` (4.2%)** candidates—shipping **`22/24` false certifications** (1 additional broken patch was safely `verifier_rejected` in `verified (luna)`).
- Both `astra` arms passed Suite v2 on **`11/12` (91.7%)** candidates (`5/6` binary, `6/6` tiered; unclustered Fisher exact **`p = 2.31 × 10⁻⁷`** for `11/12` vs. `1/24`, and **`p = 1.18 × 10⁻⁵`** for `6/6` tiered vs. `1/24`—both caveats apply: repeated trials on 2 tasks are correlated, and Suite v2 graders include probes originally surfaced by `astra` in v3).
- Across all 5 tasks, `verified_tiered` reached **`14/15` (93.3%)** automated Suite v2 Candidate Pass (`13/13` non-timeout trials plus `1/2` timed-out trials) vs. `8/15` (`53.3%`) for both `baseline` and `verified (luna)` (unclustered Fisher `p = 0.0352`) and `6/15` (`40.0%`) for `verified (claude)` (`p = 0.0052`). The difference between `verified_tiered (14/15)` and binary `verified (11/15)` is **not statistically significant** (`p = 0.3295`).
- **Crucially, not all 9 Attempt-2 `unnecessary_rejection` verdicts in `verified_tiered` were clean patches:**
  - **Task 10 (`3/3`) & Task 17 (`1/3`):** Synthetic fuzzing extremes (`"1e4300"`, `600` nested arrays, `5,000` opening `[` brackets).
  - **Task 18 (`3/3`) & Task 17 (`1/3`):** Legitimate specification defects that **escaped Suite v2 hidden tests**—independently reproduced on Node.js 24 (e.g., splitting `'2\r'` and `'\n{}\r\n'` across chunks returned `INVALID_HEADER` and dropped the valid frame, directly violating `WIRE_PROTOCOL.md`; unconditional `Buffer.from(chunk)` copied an 8 MiB payload while in oversized-skip state; unrecovered `WriteAheadLog.append()` without prior `read_all()`). Thus the `93.3%` figure is strictly **automated Suite v2 Candidate Pass**, not fully adjudicated spec correctness.

### C. Why `verified (luna -> luna)` Underperformed `self_review (luna -> luna)`
In Study v3, `self_review` (`luna -> luna`) was confounded against `verified` (`luna -> astra`) across both model tier and narrative inclusion. Holding the model constant in Study v4 (`luna -> luna`):
- `self_review`: `7/15` (46.7%) certified, `10/15` (66.7%) candidate pass, `5` false certifications, `554k` mean tokens.
- `verified (luna -> luna)`: `5/15` (33.3%) certified, `8/15` (53.3%) candidate pass, `6` false certifications, `684k` mean tokens.

Fresh-context isolation with the **same** mid-tier model did not catch any Task 17 or Task 18 defects (`0/6` candidate pass) and spent more tokens rejecting already-passing Task 10 and Task 15 patches.

---

## 4. Methodological Caveats

- **In-sample Suite v2 grader bias:** Because `hidden_grader_v2/` was constructed from defects surfaced in Study v3 (mostly by `gpt-6.3-astra`), `astra`'s recall and repair advantage on Suite v2 is partly circular. Fresh held-out tasks with graders written prior to verifier exposure are needed to measure out-of-sample generalization.
- **Small clustered sample (`n = 15` per arm across 5 tasks):** Clustered 95% CIs are wide (e.g. `[13.3%, 93.3%]` for `baseline`), and Fisher exact p-values above treat trials as independent Bernoulli observations rather than task-clustered blocks.
- **No "retry without feedback" control arm yet:** Study v4 did not include a blind second-attempt baseline (`baseline` with 2 attempts and no verifier critique), so part of Attempt-2's gain could come from a second generation pass rather than verifier critique alone—scheduled for Study v5.
- **Token ceiling vs. equal spend:** `--max-trial-tokens 900000` is checked between agent calls rather than mid-call; `7/90` trials exceeded 900k on their final call (`budget_exceeded=true`), and non-timeout mean spend ranged from `280k` to `776k`.
- **Task 10 prompt clarification between v3 and v4 replay:** Experiment 1 replayed frozen Study v3 patches (whose `workspace/` templates match SHA-256 identically) using the clarified v4 `task.toml` prompt text on Task 10, so all five replay verifiers judged Task 10 against the unambiguous specification.
- **Sanitized trace commitment:** Committed JSONL files in `benchmarks/v4/` preserve full diffs, lossless base64 patches, SHA-256 fingerprints, verifier verdicts (`blocking_findings` / `advisory_findings`), and exact token/latency telemetry while stripping verbose `raw_output` logs and redacting local host paths (`<awty_ws_tmp>`, `<user_home>`). Local CLI runs executed on Windows with explicit sandbox bypass (`--unsafe-bypass-sandbox` in `v1.0.1+`).
