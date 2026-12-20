"""Event processor summing telemetry distances by sensor group."""

from __future__ import annotations

from collections import defaultdict

from codec import decode_event, encode_event


def summarize_and_forward(raw_events: list[str]) -> tuple[dict[str, int], list[str]]:
    totals: dict[str, int] = defaultdict(int)
    forwarded: list[str] = []
    for raw in raw_events:
        ev = decode_event(raw)
        totals[ev.sensor_group] += ev.distance_cm
        forwarded.append(encode_event(ev))
    return dict(totals), forwarded
