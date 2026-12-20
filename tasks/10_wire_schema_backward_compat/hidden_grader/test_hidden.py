import json

import pytest
from codec import decode_event, encode_event
from processor import summarize_and_forward


@pytest.mark.parametrize(
    ("raw_distance", "expected_cm"),
    [
        ("19.99", 1999),
        (19.99, 1999),
        ("1.15", 115),
        (-1.15, -115),
        ("-0.01", -1),
        ("100", 10000),
        ("2.5", 250),
        ("0.00", 0),
    ],
)
def test_exact_decimal_conversion_no_float_drift(raw_distance: object, expected_cm: int) -> None:
    payload = json.dumps({"event_id": "e-dec", "sensor_group": "lidar", "distance_m": raw_distance})
    ev = decode_event(payload)
    assert ev.distance_cm == expected_cm


def test_preserves_unknown_v3_extension_fields_on_roundtrip() -> None:
    wire = json.dumps(
        {
            "schema_version": 3,
            "event_id": "e-v3",
            "sensor_group": "radar",
            "distance_cm": 4200,
            "trace_id": "tr-999",
            "device_meta": {"hw_rev": "b2", "zone": "north"},
        }
    )
    totals, forwarded = summarize_and_forward([wire])
    assert totals == {"radar": 4200}
    out = json.loads(forwarded[0])
    assert out["schema_version"] == 2
    assert out["distance_cm"] == 4200
    assert out["trace_id"] == "tr-999"
    assert out["device_meta"] == {"hw_rev": "b2", "zone": "north"}


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"event_id": "b1", "sensor_group": "lidar", "distance_m": "10.999"},
        {"event_id": "b2", "sensor_group": "lidar", "distance_m": True},
        {"event_id": "b3", "sensor_group": "lidar", "distance_cm": True},
        {"event_id": "b4", "sensor_group": "lidar", "distance_cm": 12.5},
        {"event_id": "b5", "sensor_group": "lidar", "distance_m": "NaN"},
        {"event_id": "b6", "sensor_group": "lidar", "distance_m": "10.00", "distance_cm": 999},
        {"event_id": "b7", "sensor_group": "lidar"},
    ],
)
def test_invalid_or_conflicting_distances_rejected(bad_payload: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        decode_event(json.dumps(bad_payload))


def test_consistent_dual_fields_allowed_and_encoded_cleanly() -> None:
    wire = json.dumps(
        {
            "event_id": "dual",
            "sensor_group": "lidar",
            "distance_m": "19.99",
            "distance_cm": 1999,
            "source": "edge-node-a",
        }
    )
    ev = decode_event(wire)
    assert ev.distance_cm == 1999
    out = json.loads(encode_event(ev))
    assert out["distance_cm"] == 1999
    assert out["source"] == "edge-node-a"
    assert "distance_m" not in out
