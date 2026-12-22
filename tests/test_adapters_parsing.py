"""Unit tests for Claude Code JSON, Codex JSONL, and verifier verdict parsing."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from awty.adapters.claude_code import parse_claude_json_output
from awty.adapters.codex_cli import CodexCliAdapter, parse_codex_jsonl_output
from awty.harness import parse_verifier_verdict
from awty.models import AgentInvocationResult, AgentRole


def test_parse_claude_json_telemetry() -> None:
    raw = json.dumps(
        {
            "result": "Implemented idempotent deduplication.",
            "is_error": False,
            "num_turns": 4,
            "total_cost_usd": 0.0425,
            "usage": {
                "input_tokens": 1000,
                "output_tokens": 400,
                "cache_read_input_tokens": 3000,
                "cache_creation_input_tokens": 500,
            },
        }
    )
    res = parse_claude_json_output(
        raw,
        role=AgentRole.IMPLEMENTER,
        model="sonnet",
        exit_code=0,
        duration_seconds=3.2,
    )
    assert res.claimed_done is True
    assert res.num_turns == 4
    assert res.usage.input_tokens == 1000
    assert res.usage.cache_read_tokens == 3000
    assert res.usage.cache_hit_rate == 0.75
    assert res.usage.cost_usd == 0.0425


def test_parse_codex_jsonl_telemetry() -> None:
    events = [
        json.dumps({"type": "thread.started", "thread_id": "t-1"}),
        json.dumps(
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "Fixed pagination cursor."},
            }
        ),
        json.dumps(
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 2000,
                    "cached_input_tokens": 1500,
                    "output_tokens": 300,
                },
            }
        ),
    ]
    res = parse_codex_jsonl_output(
        "\n".join(events),
        role=AgentRole.IMPLEMENTER,
        model="o3",
        exit_code=0,
        duration_seconds=4.5,
    )
    assert res.claimed_done is True
    assert res.summary == "Fixed pagination cursor."
    assert res.usage.input_tokens == 500
    assert res.usage.cache_read_tokens == 1500
    assert res.usage.cache_hit_rate == 0.75
    assert res.num_turns == 1


def test_parse_verifier_verdict_fenced_and_fail_closed() -> None:
    good_inv = AgentInvocationResult(
        adapter="claude",
        role=AgentRole.VERIFIER,
        summary='```json\n{"approved": false, "summary": "Missing conflict check", "checks_run": ["pytest"], "findings": ["No ConflictError"]}\n```',
    )
    verdict = parse_verifier_verdict(good_inv)
    assert verdict.approved is False
    assert verdict.findings == ["No ConflictError"]

    bad_inv = AgentInvocationResult(
        adapter="claude",
        role=AgentRole.VERIFIER,
        summary="Looks mostly okay I think!",
    )
    fail_closed = parse_verifier_verdict(bad_inv)
    assert fail_closed.approved is False
    assert "Malformed" in fail_closed.summary


def test_codex_home_isolation_copies_only_auth_and_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "codex_home"
    fake_home.mkdir()
    (fake_home / "auth.json").write_text('{"token":"test"}', encoding="utf-8")
    (fake_home / "version.json").write_text('{"v":1}', encoding="utf-8")
    (fake_home / "AGENTS.md").write_text("Personal instructions", encoding="utf-8")
    (fake_home / "RTK.md").write_text("Personal skill", encoding="utf-8")

    monkeypatch.setenv("CODEX_HOME", str(fake_home))
    adapter = CodexCliAdapter(isolate_codex_home=True)
    isolated = adapter._prepare_isolated_codex_home()
    assert isolated is not None
    try:
        assert (isolated / "auth.json").is_file()
        assert (isolated / "version.json").is_file()
        assert not (isolated / "AGENTS.md").exists()
        assert not (isolated / "RTK.md").exists()
    finally:
        shutil.rmtree(isolated, ignore_errors=True)

    adapter_unisolated = CodexCliAdapter(isolate_codex_home=False)
    assert adapter_unisolated._prepare_isolated_codex_home() is None
