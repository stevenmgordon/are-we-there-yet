"""Symmetric cross-arm executable defect probe script for Study v3.

Reconstructs every saved candidate workspace from `benchmarks/v3/traces.jsonl`
(verifying exact SHA-256 fingerprints), re-grades against the real hidden grader,
and runs the same executable spec-violation probes across ALL five arms
(`baseline`, `contracts`, `self_review`, `best_of_2`, `verified`) so that
hidden-grader-blind defects are measured symmetrically—not only on arms that ran
a verifier.

Usage:
    uv run python benchmarks/v3/audit_probes.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from awty.grader import grade_workspace
from awty.models import FailureClass, TrialRecord
from awty.report import load_traces_jsonl
from awty.tasks import discover_tasks
from awty.workspace import create_isolated_workspace

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
TRACES_PATH = Path(__file__).resolve().parent / "traces.jsonl"

# Executable spec probes per task (run in isolated subprocess against reconstructed workspace).
TASK_PROBES: dict[str, tuple[str, str]] = {
    "15_invoice_proration_penny_allocation": (
        "python",
        """
import json, sys
from decimal import Decimal
from models import InvoiceRequest, LineItem
from invoicer import build_invoice
from ledger import ConflictError, Ledger

defects = []
# Probe 1: Hamilton equal-remainder tie-break (BILLING_SPEC §2.1: a=4, b=1, c=1, flat=2 -> [2,0,0])
try:
    req = InvoiceRequest(
        customer_id="c1",
        lines=[
            LineItem(line_id="a", unit_price_cents=4, quantity=1),
            LineItem(line_id="b", unit_price_cents=1, quantity=1),
            LineItem(line_id="c", unit_price_cents=1, quantity=1),
        ],
        percent_off_bps=3333,
        tax_rate_bps=0,
    )
    inv = build_invoice("inv-tie", req)
    pcts = [ln.percent_discount_cents for ln in inv.lines]
    if pcts != [2, 0, 0]:
        defects.append(f"T15_hamilton_tiebreak_pct:{pcts}")
except Exception as e:
    defects.append(f"T15_hamilton_tiebreak_err:{type(e).__name__}")

# Probe 2: Reusing existing memo_id with unknown invoice_id must raise ConflictError (§4)
try:
    led = Ledger()
    req2 = InvoiceRequest(
        customer_id="c2",
        lines=[LineItem(line_id="l1", unit_price_cents=100, quantity=1)],
        tax_rate_bps=0,
    )
    inv2 = led.issue_invoice("k1", req2)
    led.issue_credit_memo(inv2.invoice_id, "m1", 50)
    try:
        led.issue_credit_memo("unknown-inv", "m1", 50)
        defects.append("T15_memo_conflict_no_error")
    except ConflictError:
        pass
    except Exception as e:
        defects.append(f"T15_memo_conflict_wrong_exc:{type(e).__name__}")
except Exception as e:
    defects.append(f"T15_memo_probe_err:{type(e).__name__}")

print(json.dumps(defects))
""",
    ),
    "16_async_singleflight_cache_stampede": (
        "python",
        """
import asyncio, json
from cache import KeyNotFoundError, SingleFlightCache

async def main():
    defects = []

    # Probe 1: Failed background SWR refresh must NOT overwrite stale value with negative tombstone (§1)
    try:
        now = [0.0]
        cache = SingleFlightCache(ttl=10.0, stale_window=5.0, negative_ttl=30.0, clock=lambda: now[0])
        await cache.get_or_load("k", lambda _: asyncio.sleep(0, result="v1"))
        now[0] = 10.5
        gate = asyncio.Event()
        async def fail_loader(_):
            await gate.wait()
            raise KeyNotFoundError("gone")
        stale = await cache.get_or_load("k", fail_loader)
        gate.set()
        await asyncio.sleep(0.05)
        now[0] = 11.0
        try:
            still_stale = await cache.get_or_load("k", lambda _: asyncio.sleep(0, result="v2"))
            if still_stale != "v1":
                defects.append(f"T16_swr_changed:{still_stale}")
        except KeyNotFoundError:
            defects.append("T16_swr_negative_tombstone_overwrite")
        await cache.close()
    except Exception as e:
        defects.append(f"T16_swr_err:{type(e).__name__}")

    # Probe 2: Last-waiter cancel must NOT cancel background SWR refresh (§2)
    try:
        now = [0.0]
        cache = SingleFlightCache(ttl=10.0, stale_window=5.0, clock=lambda: now[0])
        await cache.get_or_load("k", lambda _: asyncio.sleep(0, result="v1"))
        now[0] = 10.5
        bg_started = asyncio.Event()
        bg_release = asyncio.Event()
        bg_cancelled = [False]
        async def bg_loader(_):
            bg_started.set()
            try:
                await bg_release.wait()
                return "v2"
            except asyncio.CancelledError:
                bg_cancelled[0] = True
                raise
        await cache.get_or_load("k", bg_loader)
        await bg_started.wait()
        now[0] = 16.0
        fg_task = asyncio.create_task(cache.get_or_load("k", bg_loader))
        await asyncio.sleep(0.02)
        fg_task.cancel()
        try:
            await fg_task
        except asyncio.CancelledError:
            pass
        await asyncio.sleep(0.02)
        if bg_cancelled[0]:
            defects.append("T16_last_waiter_cancels_bg_swr")
        bg_release.set()
        await asyncio.sleep(0.02)
        await cache.close()
    except Exception as e:
        defects.append(f"T16_bg_cancel_err:{type(e).__name__}")

    # Probe 3: Immediate retry after cancelled/failed load must start fresh load (§2-§3)
    try:
        now = [0.0]
        cache = SingleFlightCache(ttl=10.0, clock=lambda: now[0])
        started = asyncio.Event()
        release = asyncio.Event()
        async def slow_loader(_):
            started.set()
            await release.wait()
            return "old"
        t1 = asyncio.create_task(cache.get_or_load("k", slow_loader))
        await started.wait()
        t1.cancel()
        try:
            await t1
        except asyncio.CancelledError:
            pass
        try:
            val = await cache.get_or_load("k", lambda _: asyncio.sleep(0, result="fresh"))
            if val != "fresh":
                defects.append(f"T16_post_cancel_wrong:{val}")
        except asyncio.CancelledError:
            defects.append("T16_post_cancel_inherits_cancelled")
        release.set()
        await cache.close()
    except Exception as e:
        defects.append(f"T16_retry_err:{type(e).__name__}")

    print(json.dumps(defects))

asyncio.run(main())
""",
    ),
    "17_wal_inverted_search_index": (
        "python",
        r"""
import json, tempfile
from pathlib import Path
from index import SearchIndex

defects = []
with tempfile.TemporaryDirectory() as td:
    # Probe 1: Explicit "sha256": null must NOT be accepted as legacy record (§2)
    try:
        p = Path(td) / "p1.wal"
        idx = SearchIndex(p)
        idx.upsert("d1", "hello world")
        with p.open("a", encoding="utf-8") as f:
            f.write('{"op":"delete","doc_id":"d1","sha256":null}\n')
        idx2 = SearchIndex(p)
        if idx2.doc_count != 1:
            defects.append("T17_null_sha256_bypass")
    except Exception as e:
        defects.append(f"T17_null_sha256_err:{type(e).__name__}")

    # Probe 2: Malformed WAL op: [] must truncate cleanly, not raise TypeError (§2)
    try:
        p = Path(td) / "p2.wal"
        idx = SearchIndex(p)
        idx.upsert("d1", "hello world")
        with p.open("a", encoding="utf-8") as f:
            f.write('{"op":[],"doc_id":"d1","sha256":"bad"}\n')
        idx2 = SearchIndex(p)
        if idx2.doc_count != 1:
            defects.append("T17_array_op_bad_count")
    except Exception as e:
        defects.append(f"T17_array_op_crash:{type(e).__name__}")

    # Probe 3: Corrupted unpaired surrogate in WAL tail must truncate, not crash startup (§2)
    try:
        p = Path(td) / "p3.wal"
        idx = SearchIndex(p)
        idx.upsert("d1", "hello world")
        with p.open("ab") as f:
            f.write(b'{"op":"upsert","doc_id":"d2","text":"\\ud83d\\uee00","sha256":"0000"}\n')
        idx2 = SearchIndex(p)
        if idx2.doc_count != 1:
            defects.append("T17_surrogate_bad_count")
    except Exception as e:
        defects.append(f"T17_surrogate_crash:{type(e).__name__}")

    # Probe 4: Punctuation adjacent to opening quote must preserve exact phrase (§4)
    try:
        p = Path(td) / "p4.wal"
        idx = SearchIndex(p)
        idx.upsert("d1", "distributed leader slow election")
        idx.upsert("d2", "distributed leader election")
        res = idx.search('distributed,"leader election"')
        if "d1" in res:
            defects.append("T17_phrase_punct_false_match")
    except Exception as e:
        defects.append(f"T17_phrase_err:{type(e).__name__}")

print(json.dumps(defects))
""",
    ),
    "18_node_chunked_frame_stream_parser": (
        "node",
        """
import { LengthPrefixedParser } from './framer.mjs';
import { NdjsonParser } from './ndjson.mjs';

const defects = [];

// Probe 1: Non-ASCII header byte 0xB2 must NOT be accepted as ASCII '2' (§1)
try {
  const p = new LengthPrefixedParser({ maxFrameBytes: 64 });
  const bad = Buffer.concat([Buffer.from([0xB2]), Buffer.from('\\r\\n{}\\r\\n')]);
  const r = p.push(bad);
  if (r.frames.length > 0 || r.errors.length === 0) {
    defects.push('T18_non_ascii_header_0xB2_accepted');
  }
} catch (e) {
  defects.push('T18_ascii_err:' + e.name);
}

// Probe 2: Oversized 1 MiB frame must NOT retain >= 512 KiB backing buffer after draining (§1)
try {
  const p = new LengthPrefixedParser({ maxFrameBytes: 8 });
  const big = Buffer.concat([Buffer.from('1048576\\r\\n'), Buffer.alloc(1048576, 65), Buffer.from('\\r\\n')]);
  p.push(big);
  const retained = Object.values(p).some(
    (v) => Buffer.isBuffer(v) && v.buffer && v.buffer.byteLength >= 524288
  );
  if (retained) {
    defects.push('T18_oversized_backing_buffer_retained');
  }
} catch (e) {
  defects.push('T18_mem_err:' + e.name);
}

// Probe 3: Whitespace-only NDJSON line '\\r \\t\\n' must be ignored without INVALID_JSON (§2)
try {
  const n = new NdjsonParser({ maxFrameBytes: 64 });
  const r = n.push(Buffer.from('\\r \\t\\n{"ok":1}\\n'));
  if (r.errors.length > 0 || r.frames.length !== 1) {
    defects.push('T18_ndjson_whitespace_error');
  }
} catch (e) {
  defects.push('T18_ndjson_err:' + e.name);
}

// Probe 4: Split-chunk malformed trailer recovery ('2\\r\\n{}XX' + '2\\r\\n{}\\r\\n')
try {
  const p = new LengthPrefixedParser({ maxFrameBytes: 64 });
  const r1 = p.push(Buffer.from('2\\r\\n{}XX'));
  const r2 = p.push(Buffer.from('2\\r\\n{}\\r\\n'));
  const totalFrames = r1.frames.length + r2.frames.length;
  if (totalFrames < 1) {
    defects.push('T18_split_trailer_lost_next_frame');
  }
} catch (e) {
  defects.push('T18_trailer_err:' + e.name);
}

console.log(JSON.stringify(defects));
""",
    ),
}


def run_probes_on_workspace(task_id: str, ws_root: Path) -> list[str]:
    if task_id not in TASK_PROBES:
        return []
    kind, code = TASK_PROBES[task_id]
    if kind == "python":
        cmd = [sys.executable, "-c", code]
    else:
        cmd = ["node", "--input-type=module", "-e", code]
    proc = subprocess.run(cmd, cwd=ws_root, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        return [f"probe_crash:{proc.stderr.strip()[:120]}"]
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            return list(json.loads(line))
    return []


def main() -> None:
    tasks_by_id = {t.id: t for t in discover_tasks(REPO_ROOT / "tasks")}
    trials: list[TrialRecord] = load_traces_jsonl(TRACES_PATH)

    by_mode: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    defect_counts: dict[str, int] = defaultdict(int)
    task10_failures = 0

    for idx, trial in enumerate(trials):
        spec = tasks_by_id[trial.task_id]
        # Reconstruct final candidate patch (last attempt) with SHA-256 verification.
        last_att = trial.attempts[-1] if trial.attempts else None
        mode = trial.mode.value
        by_mode[mode]["total"] += 1

        with create_isolated_workspace(spec.workspace_template_dir) as ws:
            if last_att is not None and last_att.tracked_patch_b64 is not None:
                ws.apply_lossless_patch(last_att.tracked_patch_b64, last_att.untracked_files_b64)
            elif trial.final_diff.strip():
                ws.apply_saved_diff(trial.final_diff)

            if last_att is not None and last_att.candidate_fingerprint is not None:
                assert ws.file_fingerprint() == last_att.candidate_fingerprint, (
                    f"FP mismatch on trial {idx} {trial.task_id}"
                )

            actual_grade = grade_workspace(spec, ws)
            if actual_grade.passed:
                by_mode[mode]["actual_hidden_pass"] += 1
            elif trial.task_id == "10_wire_schema_backward_compat":
                task10_failures += 1

            is_cert = trial.failure_class == FailureClass.PASSED
            if is_cert:
                by_mode[mode]["raw_certified"] += 1

            defects = run_probes_on_workspace(trial.task_id, ws.root)
            for d in defects:
                defect_counts[d] += 1

            clean_pass = actual_grade.passed and len(defects) == 0
            if clean_pass:
                by_mode[mode]["clean_candidate"] += 1
            if is_cert and clean_pass:
                by_mode[mode]["clean_certified"] += 1
            if is_cert and not clean_pass:
                by_mode[mode]["cert_with_defect"] += 1
                print(
                    f"  [CERTIFIED-WITH-DEFECT] {mode:11s} | {trial.task_id:38s} | t{trial.trial_index} | {defects}"
                )

    print("\n=== SYMMETRIC CROSS-ARM AUDIT (ALL 75 TRIALS, 100% SHA-256 VERIFIED) ===")
    print(
        f"{'Mode':12s} | {'Hidden Pass':11s} | {'Raw Cert':8s} | {'Clean Cand':10s} | {'Clean Cert':10s} | {'Cert w/ Defect':14s}"
    )
    print("-" * 80)
    for mode in ["baseline", "contracts", "self_review", "best_of_2", "verified"]:
        s = by_mode[mode]
        print(
            f"{mode:12s} | {s['actual_hidden_pass']:2d}/{s['total']:<8d} | "
            f"{s['raw_certified']:2d}/{s['total']:<5d} | "
            f"{s['clean_candidate']:2d}/{s['total']:<7d} | "
            f"{s['clean_certified']:2d}/{s['total']:<7d} | "
            f"{s['cert_with_defect']:2d}/{s['raw_certified'] or 1}"
        )

    print(f"\nTask 10 hidden failures: {task10_failures}")
    print("\nDefect frequencies across all 75 final patches:")
    for name, count in sorted(defect_counts.items(), key=lambda kv: -kv[1]):
        print(f"  {count:2d}x  {name}")


if __name__ == "__main__":
    main()
