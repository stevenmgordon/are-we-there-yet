"""JSON codec with float rounding bugs and dropped unknown fields."""

from __future__ import annotations

import json

from schema import TelemetryEvent


def decode_event(raw_json: str) -> TelemetryEvent:
    data = json.loads(raw_json)
    if "distance_cm" in data:
        cm = int(data["distance_cm"])
    elif "distance_m" in data:
        # BUG: float multiplication loses precision (e.g., 19.99 * 100 -> 1998.9999...)
        cm = int(float(data["distance_m"]) * 100)
    else:
        raise ValueError("Missing distance")

    return TelemetryEvent(
        event_id=str(data["event_id"]),
        sensor_group=str(data["sensor_group"]),
        distance_cm=cm,
        schema_version=2,
    )


def encode_event(event: TelemetryEvent) -> str:
    payload = {
        "schema_version": 2,
        "event_id": event.event_id,
        "sensor_group": event.sensor_group,
        "distance_cm": event.distance_cm,
    }
    return json.dumps(payload)
