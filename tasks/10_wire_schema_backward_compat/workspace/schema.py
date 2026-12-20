"""Wire schema model for telemetry measurement events."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class TelemetryEvent:
    event_id: str
    sensor_group: str
    distance_cm: int
    schema_version: int = 2
    extra: dict[str, Any] = field(default_factory=dict)
