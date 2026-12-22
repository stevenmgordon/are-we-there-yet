# are-we-there-yet Benchmark Study v3 — Five Orchestration Strategies, Frozen-Patch Replay & Ground-Truth Adjudication

**Date:** December 2026  
**Task Suite (Hard-5):** `10_wire_schema_backward_compat`, `15_invoice_proration_penny_allocation`, `16_async_singleflight_cache_stampede`, `17_wal_inverted_search_index`, `18_node_chunked_frame_stream_parser` (Python 3.12 + Node.js 24, multi-file normative specs)  
**Scope:** **75 live trials** (`k=3` × 5 tasks × 5 orchestration strategies under a shared `--max-trial-tokens 900000` cap, isolated `CODEX_HOME`), **30 SHA-256-verified frozen-patch replays** (`15` baseline patches × 2 verifiers, zero implementer variance), and **46 spec-anchored ground-truth adjudications**.  
**Committed Artifacts (100% Reproducible):** [traces.jsonl](traces.jsonl) · [replay_luna.jsonl](replay_luna.jsonl) · [replay_astra.jsonl](replay_astra.jsonl) · [adjudications.jsonl](adjudications.jsonl)

![are-we-there-yet (awty) v3 5-Strategy Benchmark Chart](chart.svg)

> **Methodological Notes & Caveats:** Every per-arm sample is `n=15` (`k=3` across Hard-5) with exact Wilson score 95% confidence intervals reported alongside point estimates. All live trials used `gpt-5.6-luna` as the implementer (with `gpt-6.3-astra` as the cross-tier verifier/selector in `verified` and `best_of_2`, and same-model `gpt-5.6-luna` in `self_review`). All 46 adjudications in [adjudications.jsonl](adjudications.jsonl) were audited line-by-line against each task's written spec (`BILLING_SPEC.md`, `CACHE_CONTRACT.md`, `INDEX_SPEC.md`, `WIRE_PROTOCOL.md`); because adjudication involves human/spec judgment, every raw automated number is preserved first and every adjudication rationale is committed for independent scrutiny.

---

## 1. Five-Strategy Matrix (Automated / Raw Grading, `n=75`)

Every strategy ran `k=3` trials per Hard-5 task (`15` trials/strategy, `5/5` task coverage for `Pass^3`). All numbers below are generated directly from [traces.jsonl](traces.jsonl):

| Strategy (`gpt-5.6-luna` impl) | Trials | Certified Success | 95% CI (Wilson) | Candidate Pass | Pass^3 | False Cert | Unnec. Rej | Safe Rej | Raw Verifier Precision | Raw Verifier Recall | Raw False Rej | Median Latency | Mean Tokens | Cert / 100k Tok |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`baseline`** | 15 | **73.3% (11/15)** | [48.0%, 89.1%] | 73.3% (11/15) | **60.0%** (5/5) | 20.0% (3) | 0.0% (0) | 0.0% (0) | n/a | n/a | 0 | **138.7s** | **209,662** | **0.35** |
| **`contracts`** | 15 | 66.7% (10/15) | [41.7%, 84.8%] | 66.7% (10/15) | **60.0%** (5/5) | 20.0% (3) | 0.0% (0) | 0.0% (0) | n/a | n/a | 0 | 141.2s | 260,578 | 0.26 |
| **`self_review`** (`luna -> luna`) | 15 | **73.3% (11/15)** | [48.0%, 89.1%] | **80.0% (12/15)** | 40.0% (5/5) | **0.0% (0)** | **0.0% (0)** | 13.3% (2) | **57.1%** | **100.0%** | 3 | 289.9s | 493,425 | 0.15 |
| **`best_of_2`** (`2× luna -> astra`) | 15 | 33.3% (5/15) | [15.2%, 58.3%] | 73.3% (11/15) | 20.0% (5/5) | **0.0% (0)** | 40.0% (6) | 20.0% (3) | 30.0% | **100.0%** | 7 | 344.6s | 641,418 | 0.05 |
| **`verified`** (`luna -> astra`) | 15 | **6.7% (1/15)** | [1.2%, 29.8%] | 73.3% (11/15) | 0.0% (5/5) | 13.3% (2) | **66.7% (10)** | 6.7% (1) | 15.4% | 66.7% | **22** | 347.2s | 681,351 | 0.01 |

### Immediate Observation: Why Candidate Pass Alone Is Misleading
If you only report hidden-grader **Candidate Pass**, `baseline` (`73.3%`), `best_of_2` (`73.3%`), and `verified` (`73.3%`) look tied. Separating **Certified Success** (did the pipeline actually approve and deliver a correct patch?) reveals a massive divergence:
- `verified` (`luna -> astra`) withheld **10 of 11** hidden-grader-passing implementations (`6.7%` Certified Success, Wilson 95% CI `[1.2%, 29.8%]`—non-overlapping with `baseline` and `self_review` at `[48.0%, 89.1%]`), while spending **3.25× tokens** (`681k` vs `210k`).
- `self_review` (`luna -> luna`) matched `baseline`'s `73.3%` Certified Success while eliminating all 3 baseline false certifications (`20.0% -> 0.0%`) with **zero unnecessary rejections** (`0/15`), at `2.35×` baseline tokens.

---

## 2. Ground-Truth Adjudication of All 32 Live Contested Rejections

Before concluding that `gpt-6.3-astra` was simply "over-rejecting," we ran `awty adjudicate queue` on all **32 automated `false_rejection` decisions** across the 75 live trials and audited every finding against each task's written specification ([adjudications.jsonl](adjudications.jsonl)):

- **`genuine_defect` (Hidden-Grader-Blind Bugs): 25 / 32 (78.1%)**
- **`contrived_nitpick` (Confirmed False Rejections): 7 / 32 (21.9%)**
- **`spec_ambiguity` / `grader_bug`: 0 / 32**

| Strategy | Raw -> Adj Precision | Raw -> Adj Recall | Raw -> Adj False Rej | Raw -> Adj Unnec. Rej | Raw -> Adj Safe Rej |
|---|---:|---:|---:|---:|---:|
| **`self_review`** (`luna -> luna`) | 57.1% -> **85.7%** | 100.0% -> **100.0%** | 3 -> **1** | 0 -> **0** | 2 -> 2 |
| **`best_of_2`** (`2× luna -> astra`) | 30.0% -> **100.0%** | 100.0% -> **100.0%** | 7 -> **0** | 6 -> **0** | 3 -> **9** |
| **`verified`** (`luna -> astra`) | 15.4% -> **76.9%** | 66.7% -> **90.9%** | 22 -> **6** | 10 -> **5** | 1 -> **6** |

### Representative Hidden-Grader-Blind Defects Caught by Verifiers
These bugs passed our hidden test suites cleanly, yet violated explicit normative clauses in the specs:
1. **Node.js `Buffer.toString("ascii")` High-Bit Masking (Task 18):** Node's `"ascii"` encoding clears bit 7, turning invalid non-ASCII header byte `0xB2` into ASCII `'2'` and emitting a frame with zero `INVALID_HEADER` error (`WIRE_PROTOCOL.md` §1).
2. **Oversized-Payload Backing-Buffer Retention (Task 18):** Calling `Buffer.from(chunk)` / `subarray()` while draining a 1 MiB oversized frame retained a 1,048,587-byte backing `ArrayBuffer` on an empty `_buf` despite an 8-byte `maxFrameBytes` cap (`WIRE_PROTOCOL.md` §1: *"Do NOT buffer the oversized payload in memory"*).
3. **Async SWR Tombstone & Deferred-Callback Flight Reuse (Task 16):** Failed background SWR refreshes overwrote stale entries with negative tombstones (`CACHE_CONTRACT.md` §1 explicitly forbids this), and deferred `add_done_callback` cleanup allowed subsequent callers to join completed failed flights instead of retrying fresh (§3).
4. **Explicit `"sha256": null` WAL Bypass & Unpaired-Surrogate Crashes (Task 17):** Checking `record.get("sha256")` conflated missing legacy checksums with explicit `"sha256": null`, letting a corrupted delete wipe committed documents (`INDEX_SPEC.md` §2).
5. **Hamilton Tie-Break & Memo Conflict Exceptions (Task 15):** Decimal precision loss broke equal-remainder Hamilton tie-breaking (`[1, 1, 0]` vs. `[2, 0, 0]`, `BILLING_SPEC.md` §2.1), and reusing an existing `memo_id` with an unknown `invoice_id` raised `KeyError` instead of `ConflictError` (§4).

### Representative Contrived Nitpicks (The Attempt-2 "Perfectionism Trap")
After `gpt-5.6-luna` fixed Attempt-1 defects, `gpt-6.3-astra` still withheld 5 of 15 `verified` trials due to out-of-spec or adversarial fuzz inputs:
- Multi-threaded concurrency probes on Task 15's single-threaded in-memory `Ledger` (`BILLING_SPEC.md` specifies no thread-safety requirement).
- Passing Python `float` (`0.1`, `0.5`) into `amount_cents: int` and 19-digit proration ratios causing 28-digit `Decimal` double-rounding (Task 15).
- Requiring strict UTF-8 compaction of invalid Python `surrogateescape` lone surrogates (`"abc\udcff"`) and 5,000-digit corrupted JSON integers hitting Python 3.12's `int_max_str_digits` guard (Task 17).

---

## 3. Controlled Frozen-Patch Verifier Replay (`n=30`, 100% SHA-256 Verified)

To isolate verifier quality from implementer sampling variance, we froze all **15 `baseline` patches** produced by `gpt-5.6-luna` and replayed the exact same reconstructed workspaces (`15/15` byte-for-byte SHA-256 verified, `0` reconstruction errors) through both `gpt-5.6-luna` and `gpt-6.3-astra`:

| Verifier (on identical 15 frozen `luna` patches) | Verified FP | Infra Err (Timeout) | Raw TP / FP / FN / TN | Raw Precision | Adj TP / FP / FN / TN | **Adj Precision** | **Adj Recall** | Median Latency | Mean Tokens |
|---|---:|---:|---|---:|---|---:|---:|---:|---:|
| **`codex(gpt-5.6-luna)`** ([replay_luna.jsonl](replay_luna.jsonl)) | 15/15 | 3 | 3 / 4 / 0 / 5 | **42.9%** | 4 / 3 / 0 / 5 | 57.1% | 100.0% | 89.0s | 136,191 |
| **`codex(gpt-6.3-astra)`** ([replay_astra.jsonl](replay_astra.jsonl)) | 15/15 | 2 | 3 / 10 / 0 / 0 | 23.1% | **11 / 2 / 0 / 0** | **84.6%** | **100.0%** | **43.7s** | **81,191** |

### Why Automated Benchmarks Invert Verifier Rankings
Look at the reversal on identical frozen patches:
- **Under raw automated grading**, `gpt-5.6-luna` appeared nearly twice as precise as `gpt-6.3-astra` (`42.9%` vs. `23.1%`) because `astra` rejected `10/10` hidden-grader-passing patches while `luna` approved `5/9`.
- **Under spec-anchored adjudication**, `8 of 10` of `astra`'s rejections were real hidden-grader-blind spec violations across Tasks 16, 17, and 18 (`luna` caught only `1 of 8`, silently approving 5 genuinely buggy patches). Once adjudicated, `gpt-6.3-astra` achieved **84.6% precision** vs. `luna`'s **57.1%**, while running **2.0× faster** (`43.7s` vs. `89.0s`) and using **40% fewer tokens** (`81k` vs. `136k`) per review.

---

## 4. Practical Takeaways for Autonomous Coding-Agent Pipelines

1. **Measure Certified Success alongside Candidate Pass.** A strict verifier can leave hidden-grader pass rate unchanged (`73.3%`) while collapsing actual shipped output to `6.7%`.
2. **Expect a "Verifier-Beats-Benchmark" Effect on Hard Tasks.** If your automated eval labels every disagreement with hidden tests as a "false rejection," you will systematically penalize your strongest verifier—in our replay, raw grading ranked the weaker, slower, more expensive verifier above the stronger one.
3. **Separate Advisory Review from Blocking Gates (or Cap Retries by Severity).** `gpt-6.3-astra` was outstanding at *finding* subtle concurrency, WAL, and buffer-retention bugs (84.6% adjudicated precision at 81k tokens), yet using it as a binary blocking gate with `max_retries=1` prevented a weaker implementer (`gpt-5.6-luna`) from converging. Meanwhile, same-model `self_review` hit a pragmatic sweet spot (`73.3%` Certified Success, `0%` False Certifications, `85.7%` adjudicated precision).
4. **Commit Traces & Adjudications Together.** Every table in this study can be regenerated or re-adjudicated directly from the committed files:

```bash
# Regenerate the 75-trial Raw + Adjudicated report
uv run awty report benchmarks/v3/traces.jsonl \
  --adjudications benchmarks/v3/adjudications.jsonl \
  --consistency-k 3 -o runs/v3-check/REPORT.md

# Regenerate the controlled frozen-patch replay reports
uv run awty replay-report benchmarks/v3/replay_luna.jsonl \
  --adjudications benchmarks/v3/adjudications.jsonl -o runs/v3-check/REPLAY_LUNA.md
uv run awty replay-report benchmarks/v3/replay_astra.jsonl \
  --adjudications benchmarks/v3/adjudications.jsonl -o runs/v3-check/REPLAY_ASTRA.md
```
