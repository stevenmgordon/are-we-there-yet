# are-we-there-yet (`awty`) Roadmap

## Current State (v1.0 — Five-Strategy Harness, Controlled v3 Study, Adjudication & Docker Grader Sandbox)

- **Core harness (`src/awty/`):**
  - **Five Orchestration Strategies (`--all-strategies` under `--max-trial-tokens`):** `baseline`, `contracts`, `self_review`, `verified`, and `best_of_2`.
  - Strict Pydantic v2 schemas (`models.py`), isolated Git workspaces diffing against `baseline_sha` (`workspace.py`), deterministic Outcome Contract gate (`contract.py`), and isolated out-of-workspace hidden grading using `python -I` (`PYTHONSAFEPATH=1`), `--noconftest`, a dedicated `pytest.ini`, and optional hardened `--docker-grader-image` containers (`grader.py`, `sandbox.py`, `Dockerfile.sandbox`).
  - **Execution-Backed Independent Verifier & Selector with Rollback & Schema Integrity:** SHA-256 workspace & `HEAD` rollback fence, strict JSON-boolean schema validation, and `verifier_error` isolation (`harness.py`).
  - **Candidate Pass vs. Certified Success, Wilson 95% CIs & Budget Efficiency:** Tracks Candidate Pass, Certified Success, Wilson 95% CIs, False Certification, Unnecessary Rejection, Safe Rejection, Certified Success per 100k Tokens / Dollar, and full-coverage `Pass^k` (`metrics.py`, `report.py`).
  - **Lossless SHA-256-Verified Verifier Replay (`awty replay-verify` / `replay-report`) & Ground-Truth Adjudication (`awty adjudicate`):** Byte-for-byte verified candidate reconstruction with incremental JSONL streaming and side-by-side Raw vs. Adjudicated reporting (`replay.py`, `adjudication.py`).
- **20-Task Multi-Language Suite (`tasks/01`–`20` across Python 3.12 + Node.js 24)**
- **Published Benchmark Studies:**
  - **[Study v3 (Controlled 5-Strategy + Frozen-Patch Replay + Adjudication)](benchmarks/v3/RESULTS.md):** 75 live trials (`k=3` on Hard-5), 30 SHA-256-verified frozen-patch replays (`gpt-5.6-luna` vs. `gpt-6.3-astra`), and 46 committed spec-anchored adjudications with full reproducible traces (`traces.jsonl`, `replay_*.jsonl`, `adjudications.jsonl`).
  - **[Study v2](benchmarks/v2/RESULTS.md) & [Study v1](benchmarks/v1/RESULTS.md):** 90+ live pilot trials across Codex CLI, Claude Code CLI, and cross-model/cross-tier verification.

## Future Ideas (Post-v1.0)

1. **Severity-Tiered Verification Gates:** Compare binary pass/fail verifier gates against severity-tiered gates (`blocking` vs. `advisory`) to see whether frontier verifiers can retain their 85% bug-finding precision without triggering the Attempt-2 perfectionism trap.
2. **Harden Hidden Graders From v3 Adjudications:** Upstream the 25 hidden-grader-blind defects catalogued in `benchmarks/v3/adjudications.jsonl` into a `v2` task suite revision while preserving v1 graders for longitudinal comparisons.
3. **Additional Model Families in Controlled Replay:** Replay `benchmarks/v3/traces.jsonl` through Claude Code CLI and open-weight coding verifiers under identical SHA-256-verified candidate patches.
