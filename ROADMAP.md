# are-we-there-yet (`awty`) Roadmap

## Shipped (`v1.0.x`)

- **Core Orchestration & Verification Harness (`src/awty/`):**
  - **Six Orchestration Strategies (`--mode`, `--all-strategies`, `--max-trial-tokens`):** `baseline`, `contracts`, `self_review`, `verified`, `verified_tiered`, and `best_of_2`.
  - **Severity-Tiered Verifier Gates (`GateMode.SEVERITY_TIERED` / `verified_tiered`):** Strict 5-key schema (`blocking_findings` vs. `advisory_findings`), deterministic blocking-only certification, contradiction rejection, and blocking-only Attempt-2 repair feedback (`harness.py`, `replay.py`).
  - **Safe-by-Default CLI Permissions & Versioned Hardened Graders (`--grader-suite v1|v2`):** Native CLI read-only/workspace-write defaults with explicit `--unsafe-bypass-sandbox` opt-in; isolated `python -I` (`PYTHONSAFEPATH=1`), `--noconftest`, nonce-stamped pytest completion sentinels, forced `--test-reporter=tap` Node pass/fail verification, optional hardened Docker grader sandbox (`--docker-grader-image`, `Dockerfile.sandbox`), and `hidden_grader_v2/` on Tasks `15`–`18` while preserving `v1` graders and `workspace/` SHA-256 fingerprints (`grader.py`, `sandbox.py`).
  - **Lossless SHA-256 Replay, Offline Integrity Checking & Patch-Level Adjudication:** Complete binary/untracked patch snapshots, `awty verify-traces` standalone SHA-256 + re-grading check, `--attempt first|final`, `--mode-filter`, `--regrade`, and symmetric patch-hash defect propagation (`replay.py`, `adjudication.py`, `cli.py`).
  - **Suite-Aware Clustered Statistics & Bundled Wheel Packaging:** Wilson 95% CIs, deterministic task-clustered block-bootstrap 95% CIs, Per-Task Outcomes Matrix, suite-separated aggregation (`grader_suite`), Attempt-1-only repair-rate accounting, and wheel-bundled `tasks/` so installed `awty list` / `awty demo` work outside a repo clone (`metrics.py`, `report.py`).
- **20-Task Multi-Language Suite (`tasks/01`–`20` across Python 3.12 + Node.js 20+, CI tested on Node 22)** with clarified Task 10 dual-field specification.
- **Published Empirical Studies:**
  - **[Study v4 (`v1.0.x`)](benchmarks/v4/RESULTS.md):** 240 controlled evaluations — 150 balanced 50/50 multi-family SHA-256 replays (OpenAI Codex + Anthropic Claude, binary vs. severity-tiered) + 90 de-confounded 6-arm live Hard-5 trials on Suite v2.
  - **[Study v3](benchmarks/v3/RESULTS.md):** 75 live 5-strategy trials, 30 replays, 47 patch-level adjudications, and executable 13-probe symmetric audit (`audit_probes.py`).
  - **[Study v2](benchmarks/v2/RESULTS.md) & [Study v1](benchmarks/v1/RESULTS.md):** 90+ live pilot trials across Codex CLI and Claude Code CLI.

## Next Research & Engineering Milestones (`v1.1+`)

1. **Fresh Held-Out Task Suite (`15`–`20` Hard Tasks With Pre-Registered Graders):** Author new multi-file systems tasks whose hidden graders are finalized *before* any verifier sees them—eliminating the in-sample grader circularity observed in Study v4 and tightening task-clustered 95% CIs across broader domains.
2. **Decoupled `critic_then_gate` + Blind-Retry Control Arm:** Directly benchmark four configurations on the held-out suite: (a) `baseline`, (b) **blind 2-attempt retry without verifier feedback** (isolating critique value from a second generation pass), (c) decoupled `critic_then_gate` (frontier Attempt-1 critic + independent executable acceptance checks or low-FRR cross-family ship gate), and (d) blocking `verified` / `verified_tiered`—evaluating against a separate held-out evaluation suite distinct from the certification contract.
3. **Full Containerized Implementer Sandboxing:** Extend `Dockerfile.sandbox` from isolated grading to full containerized agent execution so untrusted CLI agents never execute directly on the host filesystem.
4. **Open-Weight Verifier Baselines:** Add an OpenAI-compatible HTTP adapter for local/open-weight verifiers (e.g. DeepSeek, Qwen, Llama) replayed over committed frozen-patch corpora for zero-variance cross-family calibration curves.
