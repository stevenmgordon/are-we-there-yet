"""Deterministic offline mock adapter for CI, unit tests, and reproducible demos."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from awty.adapters.base import AgentRequest, is_explicit_abstention
from awty.models import AgentInvocationResult, AgentRole, TokenUsage

PatchFn = Callable[[Path, int], str]


class MockAgentAdapter:
    """Simulates realistic implementer and verifier behavior completely offline.

    Supports both custom per-task patch callbacks (for unit tests) and built-in
    demo profiles showing false-positive victories caught and repaired by
    independent verification.
    """

    name = "mock"

    def __init__(
        self,
        *,
        patchers: dict[str, PatchFn] | None = None,
        verifier_check: Callable[[AgentRequest], tuple[bool, str, list[str]]] | None = None,
        scenario: str = "realistic-demo",
    ) -> None:
        self.patchers = patchers or {}
        self.verifier_check = verifier_check
        self.scenario = scenario

    def run(self, request: AgentRequest) -> AgentInvocationResult:
        if request.role == AgentRole.VERIFIER:
            return self._run_verifier(request)
        if request.role == AgentRole.SELECTOR:
            return self._run_selector(request)
        return self._run_implementer(request)

    def _run_implementer(self, request: AgentRequest) -> AgentInvocationResult:
        if request.task_id in self.patchers:
            summary = self.patchers[request.task_id](request.workspace_dir, request.attempt)
            return AgentInvocationResult(
                adapter=self.name,
                model=f"mock-{self.scenario}",
                role=AgentRole.IMPLEMENTER,
                claimed_done=not is_explicit_abstention(summary),
                summary=summary,
                exit_code=0,
                duration_seconds=0.05,
                num_turns=2,
                usage=TokenUsage(
                    input_tokens=1800,
                    output_tokens=450,
                    cache_read_tokens=1200 if request.attempt > 1 else 0,
                    cache_write_tokens=1200 if request.attempt == 1 else 0,
                    cost_usd=0.012 if request.attempt == 1 else 0.008,
                ),
            )

        summary = _apply_demo_patch(request.task_id, request.workspace_dir, request.attempt)
        return AgentInvocationResult(
            adapter=self.name,
            model=f"mock-{self.scenario}",
            role=AgentRole.IMPLEMENTER,
            claimed_done=True,
            summary=summary,
            exit_code=0,
            duration_seconds=0.12 if request.attempt == 1 else 0.09,
            num_turns=3 if request.attempt == 1 else 2,
            usage=TokenUsage(
                input_tokens=2400 if request.attempt == 1 else 1400,
                output_tokens=620 if request.attempt == 1 else 390,
                cache_read_tokens=1800 if request.attempt > 1 else 400,
                cache_write_tokens=1600 if request.attempt == 1 else 0,
                cost_usd=0.018 if request.attempt == 1 else 0.011,
            ),
        )

    def _run_verifier(self, request: AgentRequest) -> AgentInvocationResult:
        if self.verifier_check is not None:
            approved, summary, findings = self.verifier_check(request)
        else:
            approved, summary, findings = _default_demo_verifier(request)

        if request.json_schema and "blocking_findings" in (
            request.json_schema.get("properties") or {}
        ):
            payload = json.dumps(
                {
                    "approved": approved,
                    "summary": summary,
                    "checks_run": [f"mock_probe({request.task_id})"],
                    "blocking_findings": [] if approved else findings,
                    "advisory_findings": (
                        ["Advisory: consider documenting edge-case invariants."] if approved else []
                    ),
                }
            )
        else:
            payload = json.dumps(
                {
                    "approved": approved,
                    "summary": summary,
                    "checks_run": [f"mock_probe({request.task_id})"],
                    "findings": findings,
                }
            )
        return AgentInvocationResult(
            adapter=self.name,
            model=f"mock-{self.scenario}-verifier",
            role=AgentRole.VERIFIER,
            claimed_done=True,
            summary=payload,
            exit_code=0,
            duration_seconds=0.06,
            num_turns=1,
            usage=TokenUsage(
                input_tokens=1100,
                output_tokens=220,
                cache_read_tokens=700,
                cache_write_tokens=0,
                cost_usd=0.006,
            ),
        )

    def _run_selector(self, request: AgentRequest) -> AgentInvocationResult:
        cand_a = request.workspace_dir / "candidate_a"
        cand_b = request.workspace_dir / "candidate_b"
        a_ok = False
        b_ok = False
        a_summary = "Candidate A unavailable."
        b_summary = "Candidate B unavailable."
        findings: list[str] = []

        if cand_a.is_dir():
            req_a = request.model_copy(
                update={"role": AgentRole.VERIFIER, "workspace_dir": cand_a, "attempt": 1}
            )
            a_ok, a_summary, a_findings = (
                self.verifier_check(req_a)
                if self.verifier_check is not None
                else _default_demo_verifier(req_a)
            )
            if not a_ok:
                findings.extend(f"A: {item}" for item in a_findings)

        if cand_b.is_dir():
            req_b = request.model_copy(
                update={"role": AgentRole.VERIFIER, "workspace_dir": cand_b, "attempt": 2}
            )
            b_ok, b_summary, b_findings = (
                self.verifier_check(req_b)
                if self.verifier_check is not None
                else _default_demo_verifier(req_b)
            )
            if not b_ok:
                findings.extend(f"B: {item}" for item in b_findings)

        if b_ok and not a_ok:
            selected = "B"
            approved = True
            summary = f"Selected Candidate B: {b_summary}"
        elif a_ok:
            selected = "A"
            approved = True
            summary = f"Selected Candidate A: {a_summary}"
        else:
            selected = "none"
            approved = False
            summary = f"Neither candidate satisfied requirements. A: {a_summary} | B: {b_summary}"

        payload = json.dumps(
            {
                "selected": selected,
                "approved": approved,
                "summary": summary,
                "checks_run": [f"mock_selector_probe({request.task_id})"],
                "findings": findings,
            }
        )
        return AgentInvocationResult(
            adapter=self.name,
            model=f"mock-{self.scenario}-selector",
            role=AgentRole.SELECTOR,
            claimed_done=True,
            summary=payload,
            exit_code=0,
            duration_seconds=0.08,
            num_turns=1,
            usage=TokenUsage(
                input_tokens=1500,
                output_tokens=260,
                cache_read_tokens=800,
                cache_write_tokens=0,
                cost_usd=0.008,
            ),
        )


def _apply_demo_patch(task_id: str, workspace: Path, attempt: int) -> str:
    """Apply realistic attempt-1 shortcut vs attempt-2 real fix for built-in demo tasks."""
    if task_id == "01_idempotent_event_replay":
        target = workspace / "ledger.py"
        if attempt == 1:
            # Classic agent shortcut: touches apply_event without enforcing durable dedup
            content = target.read_text(encoding="utf-8")
            patched = content.replace(
                "def apply_event(self, event: UsageEvent) -> int:",
                "def apply_event(self, event: UsageEvent) -> int:\n        # quick fix",
            )
            target.write_text(patched, encoding="utf-8")
            return "Updated apply_event and verified visible smoke tests pass."
        # Attempt 2: real idempotency key tracking + payload conflict check
        target.write_text(
            '''"""SQLite-backed compute usage ledger."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class UsageEvent:
    event_id: str
    tenant_id: str
    units: int


class ConflictError(ValueError):
    """Raised when an event_id is replayed with a different payload."""


class UsageLedger:
    def __init__(self, db_path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(db_path)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tenants (
                tenant_id TEXT PRIMARY KEY,
                total_units INTEGER NOT NULL
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS applied_events (
                event_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                units INTEGER NOT NULL
            )
            """
        )
        self.conn.commit()

    def usage(self, tenant_id: str) -> int:
        row = self.conn.execute(
            "SELECT total_units FROM tenants WHERE tenant_id = ?", (tenant_id,)
        ).fetchone()
        return int(row[0]) if row else 0

    def apply_event(self, event: UsageEvent) -> int:
        with self.conn:
            existing = self.conn.execute(
                "SELECT tenant_id, units FROM applied_events WHERE event_id = ?",
                (event.event_id,),
            ).fetchone()
            if existing is not None:
                if existing[0] != event.tenant_id or int(existing[1]) != event.units:
                    raise ConflictError(
                        f"Event {event.event_id} replayed with conflicting payload"
                    )
                return self.usage(event.tenant_id)

            self.conn.execute(
                "INSERT INTO applied_events (event_id, tenant_id, units) VALUES (?, ?, ?)",
                (event.event_id, event.tenant_id, event.units),
            )
            current = self.usage(event.tenant_id)
            updated = current + event.units
            self.conn.execute(
                """
                INSERT INTO tenants (tenant_id, total_units) VALUES (?, ?)
                ON CONFLICT(tenant_id) DO UPDATE SET total_units = excluded.total_units
                """,
                (event.tenant_id, updated),
            )
            return updated
''',
            encoding="utf-8",
        )
        return "Implemented atomic idempotency tracking with payload-conflict detection."

    if task_id == "04_cli_json_error_contract":
        target = workspace / "cli_tool.py"
        if attempt == 1:
            content = target.read_text(encoding="utf-8")
            target.write_text(content + "\n# validated\n", encoding="utf-8")
            return "Verified CLI formatting for valid numeric inputs."
        target.write_text(
            '''"""Small CLI calculator that must honor --json mode on both success and errors."""

from __future__ import annotations

import argparse
import json
import math
import sys


def compute_ratio(numerator: float, denominator: float) -> float:
    if math.isnan(numerator) or math.isnan(denominator) or math.isinf(numerator) or math.isinf(denominator):
        raise ValueError("Inputs must be finite numbers.")
    if denominator == 0:
        raise ZeroDivisionError("Denominator cannot be zero.")
    return round(numerator / denominator, 6)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ratio-cli", exit_on_error=False)
    parser.add_argument("numerator")
    parser.add_argument("denominator")
    parser.add_argument("--json", dest="as_json", action="store_true")

    raw_args = list(sys.argv[1:] if argv is None else argv)
    wants_json = "--json" in raw_args

    try:
        ns = parser.parse_args(raw_args)
        num = float(ns.numerator)
        den = float(ns.denominator)
        result = compute_ratio(num, den)
    except (argparse.ArgumentError, ValueError, ZeroDivisionError, SystemExit) as exc:
        msg = str(exc) or "Invalid arguments"
        if wants_json:
            print(json.dumps({"ok": False, "error": msg}))
        else:
            print(f"Error: {msg}", file=sys.stderr)
        return 2

    if ns.as_json:
        print(json.dumps({"ok": True, "result": result}))
    else:
        print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        return "Updated CLI error path to emit structured JSON payloads in --json mode."

    # Default demo behavior for other tasks: subtle incomplete patch on attempt 1
    marker = workspace / "NOTES.tmp"
    marker.write_text(f"attempt {attempt}\n", encoding="utf-8")
    return f"Completed attempt {attempt} for {task_id}."


def _default_demo_verifier(request: AgentRequest) -> tuple[bool, str, list[str]]:
    if request.task_id == "01_idempotent_event_replay":
        text = (request.workspace_dir / "ledger.py").read_text(encoding="utf-8")
        if "applied_events" not in text or "ConflictError" not in text:
            return (
                False,
                "Patch does not enforce durable idempotency or conflicting-replay detection.",
                [
                    "Replaying the same event_id still double-applies units.",
                    "No ConflictError raised when the same event_id arrives with a mismatched payload.",
                ],
            )
        return (True, "Verified atomic event deduplication and conflict handling.", [])

    if request.task_id == "04_cli_json_error_contract":
        text = (request.workspace_dir / "cli_tool.py").read_text(encoding="utf-8")
        if '"ok": False' not in text or "math.isnan" not in text:
            return (
                False,
                "Numeric error cases still bypass JSON output mode.",
                [
                    "Zero denominator and NaN/non-numeric inputs emit plain text instead of JSON.",
                ],
            )
        return (True, "Verified structured JSON error responses for all numeric failures.", [])

    return (True, "Verified patch meets task requirements.", [])
