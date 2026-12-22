# are-we-there-yet (`awty`) Roadmap

## Shipped in `v1.0.0`

- **Core Orchestration & Verification Harness (`src/awty/`):**
  - **Six Orchestration Strategies (`--mode`, `--all-strategies`, `--max-trial-tokens`):** `baseline`, `contracts`, `self_review`, `verified`, `verified_tiered`, and `best_of_2`.
  - **Severity-Tiered Verifier Gates (`GateMode.SEVERITY_TIERED` / `verified_tiered`):** Strict 5-key schema (`blocking_findings` vs. `advisory_findings`), deterministic blocking-only certification, contradiction rejection, and blocking-only Attempt-2 repair feedback (`harness.py`, `replay.py`).
  - **Versioned Hardened Grader Suites (`--grader-suite v1|v2`):** Isolated `python -I` (`PYTHONSAFEPATH=1`), `--noconftest`, nonce-stamped pytest completion sentinels, forced `--test-reporter=tap` Node pass/fail verification, optional hardened Docker grader sandbox (`--docker-grader-image`, `Dockerfile.sandbox`), and `hidden_grader_v2/` on Tasks `15`–`18` upstreaming all 13 executable spec probes from Study v3 while keeping `v1` graders and `workspace/` SHA-256 fingerprints 100% intact (`grader.py`, `sandbox.py`).
  - **Lossless SHA-256-Verified Replay & Patch-Level Adjudication:** Complete binary/untracked patch snapshots, template + workspace SHA-256 verification, `--attempt first|final`, `--mode-filter`, `--regrade`, and symmetric patch-hash defect propagation (`replay.py`, `adjudication.py`).
  - **Clustered Statistics & Diagnostics:** Wilson 95% CIs, deterministic task-clustered block-bootstrap 95% CIs, Per-Task Outcomes Matrix, Candidate Pass vs. Certified Success separation, F1, and `Cert / 100k Tok` / `Cost / Certified` (`metrics.py`, `report.py`).
- **20-Task Multi-Language Suite (`tasks/01`–`20` across Python 3.12 + Node.js 24)** with clarified Task 10 dual-field specification.
- **Published Empirical Studies:**
  - **[Study v4 (`v1.0.0`)](benchmarks/v4/RESULTS.md):** 240 controlled evaluations — 150 balanced 50/50 multi-family SHA-256 replays (OpenAI Codex + Anthropic Claude, binary vs. severity-tiered) + 90 de-confounded 6-arm live Hard-5 trials on Suite v2.
  - **[Study v3](benchmarks/v3/RESULTS.md):** 75 live 5-strategy trials, 30 replays, 47 patch-level adjudications, and executable 13-probe symmetric audit (`audit_probes.py`).
  - **[Study v2](benchmarks/v2/RESULTS.md) & [Study v1](benchmarks/v1/RESULTS.md):** 90+ live pilot trials across Codex CLI and Claude Code CLI.

## Post-`v1.0.0` Research & Engineering Ideas

1. **Decoupled Critic-Then-Gate Orchestration Strategy (`critic_then_gate`):** Directly implement and benchmark the architecture motivated by Study v4—running a high-recall frontier verifier (`gpt-6.3-astra`) as an Attempt-1 repair critic (`blocking_findings` only), then handing final certification to deterministic test suites or a low-FRR ship gate (`claude-sonnet-5-5`).
2. **Broader Task Cluster Count (`15`–`20` Hard Tasks):** Expand the core live benchmark beyond 5 Hard tasks to tighten task-clustered 95% CIs across additional domains (SQL/migrations, concurrent HTTP, frontend state).
3. **Full Containerized Implementer Sandboxing:** Extend `Dockerfile.sandbox` from isolated grading to full containerized agent execution so untrusted CLI agents never execute directly on the host filesystem.
4. **Open-Weight Verifier Baselines:** Add an OpenAI-compatible HTTP adapter for local/open-weight verifiers (e.g. DeepSeek, Qwen, Llama) replayed over `benchmarks/v3/traces.jsonl` and `benchmarks/v4/traces.jsonl` for zero-variance cross-family calibration curves.
