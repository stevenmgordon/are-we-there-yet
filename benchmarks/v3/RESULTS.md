# are-we-there-yet Benchmark Study v3 — Orchestration Reliability, Hidden-Grader Blind Spots & Symmetric Cross-Arm Auditing

**Date:** December 2026  
**Task Suite (Hard-5):** `10_wire_schema_backward_compat`, `15_invoice_proration_penny_allocation`, `16_async_singleflight_cache_stampede`, `17_wal_inverted_search_index`, `18_node_chunked_frame_stream_parser` (Python 3.12 + Node.js 24, multi-file normative specs)  
**Scope:** **75 live trials** (`k=3` × 5 tasks × 5 strategies, `gpt-5.6-luna` implementer, isolated `CODEX_HOME`, per-trial 900k token ceiling checked between calls), **30 SHA-256-verified frozen-patch replays** (`15` baseline patches × 2 verifiers), **47 reconciled adjudications**, and an executable **13-probe symmetric cross-arm audit** ([audit_probes.py](audit_probes.py)).  
**Committed Artifacts:** [traces.jsonl](traces.jsonl) · [replay_luna.jsonl](replay_luna.jsonl) · [replay_astra.jsonl](replay_astra.jsonl) · [adjudications.jsonl](adjudications.jsonl) · [audit_probes.py](audit_probes.py)

![are-we-there-yet (awty) v3 5-Strategy Benchmark Chart](chart.svg)

> **Methodological Notes & Disclosed Limitations:**
> - **Small, clustered sample (`n=15` per arm):** Each arm is 5 tasks × 3 repeats (`k=3`). Nominal Wilson 95% CIs treat trials as i.i.d.; because outcomes cluster tightly by task, true uncertainty is wider.
> - **Not strict equal-budget spend:** `--max-trial-tokens 900000` is a ceiling checked between calls, not an equalized spend target. Five trials exceeded 900k on their final step, and mean token spend ranged from `210k` (`baseline`) to `681k` (`verified`). Timeouts record `0` tokens (excluding timeouts, mean spend is `225k` for `baseline` and `301k` for `contracts`).
> - **Run stitching & provenance:** Due to a local machine BIOS restart midway through data collection, `baseline` combines 2 runs (`12` + `3` trials) and `best_of_2` combines 3 runs (`11` + `1` + `3` trials; Task 17 therefore has trial indices `0, 1, 0` across two runs—all patches are distinct and SHA-256 verified). CLI `raw_output` was stripped from committed JSONL traces to keep repo size under 3 MB while preserving 100% lossless patches, SHA-256 fingerprints, diffs, verdicts, and token telemetry.
> - **Deterministic reports, stochastic models:** Regenerating every report, chart, patch reconstruction, and probe result from the committed files is deterministic; re-running live LLM models is inherently stochastic.
> - **Adjudication provenance:** Initial labels were produced via AI-assisted spec audit, then reconciled against two independent multi-family model audits (Opus 5.6 + GPT-6.3-Astra) and verified by executable cross-arm probes ([audit_probes.py](audit_probes.py)). Every label (`adjudicator="ai-spec-audit-reconciled"`) is committed in [adjudications.jsonl](adjudications.jsonl) for independent dispute.
> - **Confounded `self_review` vs. `verified`:** `self_review` (`luna -> luna` with implementer summary) and `verified` (`luna -> astra`, fresh context, adversarial phrasing) vary model, prompt, and narrative simultaneously; isolating those factors requires a `luna -> luna` `verified` arm.

---

## 1. Five-Strategy Matrix (Automated / Raw Grading, `n=75`)

Generated directly from [traces.jsonl](traces.jsonl) via `awty report benchmarks/v3/traces.jsonl --consistency-k 3`:

| Strategy (`gpt-5.6-luna` impl) | Trials | Certified Success | 95% CI (Wilson\*) | Candidate Pass (Hidden Grader) | Pass^3 | False Cert | Unnec. Rej | Safe Rej | Raw Verifier Precision | Raw Verifier Recall | Raw False Rej | Median Latency | Mean Tokens | Cert / 100k Tok |
|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`baseline`** | 15 | **73.3% (11/15)** | [48.0%, 89.1%] | 80.0% (12/15) | 60.0% (5/5) | 20.0% (3) | 0.0% (0) | 0.0% (0) | n/a | n/a | 0 | 138.7s | 209,662 | 0.35 |
| **`contracts`** | 15 | 66.7% (10/15) | [41.7%, 84.8%] | 80.0% (12/15) | 60.0% (5/5) | 20.0% (3) | 0.0% (0) | 0.0% (0) | n/a | n/a | 0 | 141.2s | 260,578 | 0.26 |
| **`self_review`** (`luna -> luna`) | 15 | **73.3% (11/15)** | [48.0%, 89.1%] | 86.7% (13/15) | 40.0% (5/5) | 0.0% (0) | 0.0% (0)\*\* | 13.3% (2) | 57.1% | 100.0% | 3 | 289.9s | 493,425 | 0.15 |
| **`best_of_2`** (`2× luna -> astra`) | 15 | 33.3% (5/15) | [15.2%, 58.3%] | 80.0% (12/15) | 20.0% (5/5) | 0.0% (0) | 40.0% (6) | 20.0% (3) | 30.0% | 100.0% | 7 | 344.6s | 641,418 | 0.05 |
| **`verified`** (`luna -> astra`) | 15 | **6.7% (1/15)** | [1.2%, 29.8%] | 80.0% (12/15) | 0.0% (5/5) | 13.3% (2) | 66.7% (10) | 6.7% (1) | 15.4% | 66.7% | 22 | 347.2s | 681,351 | 0.01 |

\* Nominal binomial Wilson 95% CIs (trials are clustered within 5 tasks).  
\*\* In `self_review`, 1 passing Task 18 patch was withheld due to a 180s verifier timeout (`verifier_error`), not a verifier rejection. Note also that the deterministic `contracts` gate never tripped on any trial, so its difference from `baseline` (`10/15` vs `11/15`) is pure sampling/timeout variance (two Task 16 timeouts vs one).

### Important Task-10 Caveat
All **14 final hidden-grader failures** across the entire 75-trial study come from a **single assertion** on Task 10 (`test_consistent_dual_fields_allowed`), where `gpt-5.6-luna` interpreted *"reject conflicting `distance_m` and `distance_cm`"* as rejecting *any* payload containing both fields. None of the verifier rejections on Task 10 cited that assertion (they rejected for unrelated precision/extension issues). As a result, raw Task 10 "true catches" occurred for reasons distinct from the failing hidden test, and `baseline` vs `self_review` raw False Certifications (`3/15` vs `0/15`, Fisher exact `p = 0.22`) are not statistically distinguishable.

---

## 2. The Core Finding: Symmetric Cross-Arm Executable Probe Audit

Evaluating verifiers only against hidden tests—or adjudicating only arms that ran a verifier—creates a severe **one-sided bias**: it penalizes strict verifiers for rejecting "passing" patches while crediting unverified arms for shipping patches with the exact same hidden-grader-blind defects.

To evaluate **every arm symmetrically**, [audit_probes.py](audit_probes.py) reconstructs all **75 final candidate workspaces** (100% SHA-256 fingerprint verified) and runs the same **13 executable spec-violation probes** across Tasks 15–18 on every arm:

| Strategy (`gpt-5.6-luna` impl) | True Hidden-Grader Pass | Raw Certified | **Probe-Clean Candidates** (Hidden + 13 Probes) | **Probe-Clean Certified** (Shipped & Clean) | **Certified w/ Reproducible Spec Defect** |
|---|---:|---:|---:|---:|---:|
| **`baseline`** | 12/15 | 11/15 | 5/15 | **4/15** | **7 / 11 (64%)** |
| **`contracts`** | 12/15 | 10/15 | 3/15 | **3/15** | **7 / 10 (70%)** |
| **`self_review`** (`luna -> luna`) | 13/15 | 11/15 | 5/15 | **5/15** | **6 / 11 (55%)** |
| **`best_of_2`** (`2× luna -> astra`) | 12/15 | 5/15 | 4/15 | **4/15** | **1 / 5 (20%)** |
| **`verified`** (`luna -> astra`) | 12/15 | 1/15 | **10/15** | **1/15** | **0 / 1 (0%)** |

### What Symmetric Probing Reveals
1. **Unverified and self-reviewed arms shipped hidden-grader-blind bugs at high rates:** **7/11** `baseline` certified patches, **7/10** `contracts` certified patches, and **6/11** `self_review` certified patches failed at least one executable spec probe—including Node.js `Buffer.toString("ascii")` high-bit masking (`0xB2 -> '2'`, `8×`), retaining 1 MiB backing buffers on oversized frames (`9×`), WAL startup crashes on unpaired surrogates (`11×`) or array `op` fields (`7×`), explicit `"sha256": null` WAL deletion bypass (`6×`), and failed SWR refreshes overwriting stale cache entries with negative tombstones (`6×`).
2. **Independent verification genuinely improved code quality—then refused to ship it:** In `verified` (`luna -> astra`), Attempt-2 repairs drove **Probe-Clean Candidates to `10/15`** (2× every other arm!). Yet `gpt-6.3-astra` still withheld 9 of those 10 clean candidates on Attempt 2 (due to remaining spec ambiguities, secondary edge defects, or 2 nitpicks), leaving **Certified Success at `1/15`**.
3. **Once evaluated symmetrically on clean certified deliveries**, the apparent `11/15` vs `1/15` gulf narrows dramatically (`4/15` `baseline` vs `5/15` `self_review` vs `4/15` `best_of_2` vs `1/15` `verified`; `baseline` vs `verified` Fisher `p = 0.33`). The stricter arms shipped less, but cleaner (`1/5` and `0/1` defective deliveries vs `7/11` and `6/11`), though `n=15` is too small to establish a statistical winner among clean-certified rates.

---

## 3. Patch-Level Adjudication (`n=47` Reconciled Labels)

Using `awty`'s patch-level adjudication engine ([adjudications.jsonl](adjudications.jsonl): **33 `genuine_defect`**, **3 `contrived_nitpick`**, **11 `spec_ambiguity`** across 32 live + 15 replay decisions; `33/47 = 70.2%` genuine defects overall, `23/32 = 71.9%` on live decisions), any `genuine_defect` on a patch propagates via `patch_fingerprint_hash` to every reviewer and trial sharing that exact patch.

### Live-Trial Raw -> Patch-Level Adjudicated Shifts
Generated directly via `awty report benchmarks/v3/traces.jsonl --adjudications benchmarks/v3/adjudications.jsonl --consistency-k 3`:

| Strategy | Raw -> Adj Certified | Raw -> Adj False Cert | Raw -> Adj Precision | Raw -> Adj Recall | Raw -> Adj False Rej | Raw -> Adj Unnec. Rej | Raw -> Adj Safe Rej |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`baseline`** | 11/15 -> **3/15**\* | 3 -> **11**\* | n/a | n/a | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| **`contracts`** | 10/15 -> 10/15\*\* | 3 -> 3\*\* | n/a | n/a | 0 -> 0 | 0 -> 0 | 0 -> 0 |
| **`self_review`** (`luna -> luna`) | 11/15 -> 11/15\*\* | 0 -> 0\*\* | 57.1% -> **100.0%** | 100.0% -> 100.0% | 3 -> **0** | 0 -> 0 | 2 -> 2 |
| **`best_of_2`** (`2× luna -> astra`) | 5/15 -> 5/15\*\* | 0 -> 0\*\* | 30.0% -> **100.0%** | 100.0% -> 100.0% | 7 -> **0** | 6 -> **0** | 3 -> **9** |
| **`verified`** (`luna -> astra`) | 1/15 -> 1/15 | 2 -> 2 | 15.4% -> **90.0%** | 66.7% -> **90.0%** | 22 -> **2** | 10 -> **2** | 1 -> **4** |

\* `baseline` patches were directly replayed through `astra` & `luna` in Section 4, so 8 patch-level `genuine_defect` judgments propagate automatically to `baseline` (`11/15 -> 3/15` certified).  
\*\* `contracts`, `self_review`, and `best_of_2` certified patches were NOT replayed through `astra`; see Section 2's symmetric `audit_probes.py` table above for their audited defect rates (`7/10`, `6/11`, `1/5`).

---

## 4. Controlled Frozen-Patch Verifier Replay (`n=30`, 100% SHA-256 Verified)

Both verifiers reviewed the **exact same 15 frozen `baseline` patches** (`15/15` SHA-256 verified, `0` reconstruction errors). Patch-level ground-truth propagation flips `luna`'s 5 approvals of known-defective patches from `TRUE_APPROVE` to **`FALSE_MISS`**:

| Verifier (identical 15 frozen `luna` patches) | Verified FP | Infra Err (Timeout) | Raw TP / FP / FN / TN | Raw Precision | Adj TP / FP / FN / TN (Excl) | **Adj Precision** | **Adj Recall** | Median Latency | Mean Tokens |
|---|---:|---:|---|---:|---|---:|---:|---:|---:|
| **`codex(gpt-5.6-luna)`** ([replay_luna.jsonl](replay_luna.jsonl)) | 15/15 | 3 | 3 / 4 / 0 / 5 | 42.9% | 4 / 1 / **5** / 0 (2) | 80.0% | **44.4%** | 89.0s | 136,191 |
| **`codex(gpt-6.3-astra)`** ([replay_astra.jsonl](replay_astra.jsonl)) | 15/15 | 2 | 2 / 11 / 0 / 0 | 15.4% | 11 / 0 / 0 / 0 (2) | 100.0%\* | 100.0%\* | **43.7s** | **81,191** |

\* **Critical Caveat on Replay Precision:** `gpt-6.3-astra` rejected **all 13 of 13** completed replays (`0` approvals). Because every non-ambiguous patch in this 15-patch baseline sample had either a Task-10 failure or a hidden-grader-blind defect, an **always-reject policy** would obtain the exact same binary confusion matrix (`11/0/0/0`) on this slice (`astra` vs `luna` precision difference is not statistically significant, Fisher `p = 0.29`). What distinguishes `astra` from an always-reject stub is qualitative and operational: it supplied reproducible, spec-grounded root causes for 9 hidden-grader-blind defects while running **2× faster** (`43.7s` vs `89.0s`) and using **40% fewer tokens** (`81k` vs `136k`) than `luna`, whereas `luna` missed 5 of those defective patches (`44.4%` adjudicated recall).

---

## 5. Reproducing Every Table & Probe Locally

```bash
# 1. Regenerate the 75-trial Raw + Patch-Level Adjudicated report
uv run awty report benchmarks/v3/traces.jsonl \
  --adjudications benchmarks/v3/adjudications.jsonl \
  --consistency-k 3 -o runs/v3-check/REPORT.md

# 2. Regenerate both frozen-patch replay reports (with shared patch-level ground truth)
uv run awty replay-report benchmarks/v3/replay_luna.jsonl \
  --adjudications benchmarks/v3/adjudications.jsonl -o runs/v3-check/REPLAY_LUNA.md
uv run awty replay-report benchmarks/v3/replay_astra.jsonl \
  --adjudications benchmarks/v3/adjudications.jsonl -o runs/v3-check/REPLAY_ASTRA.md

# 3. Run the symmetric 13-probe executable audit across all 75 SHA-256-verified workspaces
uv run python benchmarks/v3/audit_probes.py
```
