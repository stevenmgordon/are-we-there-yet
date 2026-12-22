# Changelog

All notable changes to `are-we-there-yet` (`awty`) are documented in this file.

## [1.0.1] - 2026-12-22

### Fixed
- **Repair-rate accounting (`metrics.py`, `report.py`):** Computed repair eligibility strictly from Attempt-1 failures that were caught (`repair_eligible_trials`) and used that exact denominator in Markdown reports, eliminating double-counted multi-attempt denominators and preventing passing Attempt-1 patches that regressed after a false rejection from entering the repair denominator.
- **Safe-by-default CLI sandbox permissions (`codex_cli.py`, `claude_code.py`, `cli.py`):** Defaulted `CodexCliAdapter` to native `-s workspace-write` (implementer) and `-s read-only` (verifier/selector) and `ClaudeCodeAdapter` implementers to `--permission-mode acceptEdits`, gating unrestricted sandbox bypass behind an explicit `--unsafe-bypass-sandbox` opt-in flag.
- **Standalone wheel packaging (`pyproject.toml`, `cli.py`):** Bundled `tasks/` into the wheel (`awty/_bundled_tasks`) with automatic fallback in `_default_tasks_dir()` so `awty list` and `awty demo` work outside a cloned repository.
- **Mixed grader-suite aggregation (`models.py`, `metrics.py`, `report.py`):** Grouped `ModeMetrics` by `grader_suite` so combining `v1` and `v2` trace files never silently merges different grader suites into one slice.
- **Package version consistency (`src/awty/__init__.py`):** Synced `awty.__version__` dynamically from `importlib.metadata` instead of hardcoded `"0.1.0"`.
- **Committed trace privacy (`benchmarks/v3/*.jsonl`, `benchmarks/v4/*.jsonl`):** Redacted local host file paths from text logs while preserving bit-exact base64 patches and SHA-256 fingerprints.
- **Study v4 statistical & methodological corrections (`benchmarks/v4/RESULTS.md`, `README.md`):** Added explicit in-sample circularity disclosure for Suite v2 graders and the Study v4 replay pool, distinguished automated Suite v2 pass from adjudicated spec compliance (acknowledging reproduced Task 18 defects in withheld Attempt-2 patches), corrected `13/13` non-timeout tiered passes, `22/24` non-Astra Task 17–18 false certifications, `p = 1.18e-5` (6/6 vs. 1/24) vs. `p = 2.31e-7` (11/12 vs. 1/24), `p = 0.3295` (tiered vs. binary Astra), and `5.1%` non-timeout token difference, and aligned Node.js version documentation (`Node 20+; CI/Docker Node 22`).

### Added
- **`awty verify-traces` (`cli.py`):** Standalone offline integrity command that reconstructs every saved patch in a fresh workspace, verifies template and candidate SHA-256 fingerprints byte-for-byte, and re-grades against `--grader-suite v1|v2`.
- **`--all-strategies` now runs all 6 strategies** (including `verified_tiered`).

## [1.0.0] - 2026-12-22

### Added
- **Severity-tiered verifier gates (`RunMode.VERIFIED_TIERED`, `GateMode.SEVERITY_TIERED`):** Strict 5-key JSON schema separating `blocking_findings` from `advisory_findings`, deterministic blocking-only certification, contradiction rejection, and blocking-only Attempt-2 repair feedback.
- **Versioned hardened grader suites (`--grader-suite v1|v2`):** Added `hidden_grader_v2/` on Tasks `15`–`18` upstreaming all 13 executable spec probes from Study v3 while keeping `v1` graders and `workspace/` SHA-256 fingerprints untouched, plus clarified Task `10`'s dual-field specification.
- **Task-clustered bootstrap 95% CIs, Per-Task Outcomes Matrix, and extended replay controls** (`--attempt first|final`, `--mode-filter`, `--regrade`, replay `F1`).
- **Study v4 (`benchmarks/v4/`):** 240 controlled evaluations (150 balanced multi-family SHA-256 replays across OpenAI Codex and Anthropic Claude + 90 de-confounded 6-arm live Hard-5 trials on Suite v2).

## [0.9.0] - 2026-12-22

### Added
- Five core orchestration strategies (`baseline`, `contracts`, `self_review`, `verified`, `best_of_2`), lossless SHA-256 frozen-patch replay (`awty replay-verify`), patch-level ground-truth adjudication (`awty adjudicate`), hardened `python -I` + sentinel / TAP grading, optional Docker grader sandbox (`Dockerfile.sandbox`), and Study v3 (`benchmarks/v3/`).
