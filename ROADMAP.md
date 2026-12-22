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
  - **[Study v3 (5-Strategy Matrix + Frozen-Patch Replay + Symmetric Cross-Arm Audit)](benchmarks/v3/RESULTS.md):** 75 live trials (`k=3` on Hard-5), 30 SHA-256-verified frozen-patch replays, 47 patch-level adjudications (`adjudications.jsonl`), and an executable 13-probe cross-arm audit script (`audit_probes.py`) showing how hidden tests missed real defects in approved patches across all 5 arms.
  - **[Study v2](benchmarks/v2/RESULTS.md) & [Study v1](benchmarks/v1/RESULTS.md):** 90+ live pilot trials across Codex CLI, Claude Code CLI, and cross-model/cross-tier verification.

## Future Ideas (Post-v1.0)

1. **De-Confounded `self_review` vs. `verified` & Severity-Tiered Gates:** Add a same-model `luna -> luna` `verified` arm and test severity-tiered verifier gates (`blocking` vs. `advisory`) to see whether strong verifiers can preserve their Attempt-2 bug-fixing gains (`10/15` probe-clean candidates) without withholding delivery (`1/15` certified).
2. **Clarify Task 10 & Harden Hidden Graders (Suite v2):** Clarify Task 10's dual-field prompt wording and upstream the 13 executable spec probes from `benchmarks/v3/audit_probes.py` into a `v2` task suite while keeping `v1` graders intact for longitudinal replay.
3. **Additional Model Families & Larger Samples:** Replay `benchmarks/v3/traces.jsonl` through Claude Code CLI and open-weight verifiers on the exact same SHA-256-verified candidate patches, including clean-patch controls so precision is separated from base defect rate.
