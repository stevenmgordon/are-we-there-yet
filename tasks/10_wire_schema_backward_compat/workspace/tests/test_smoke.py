import json

from processor import summarize_and_forward


def test_basic_v1_and_v2_events() -> None:
    events = [
        json.dumps({"event_id": "e1", "sensor_group": "lidar", "distance_m": "10.50"}),
        json.dumps(
            {"schema_version": 2, "event_id": "e2", "sensor_group": "lidar", "distance_cm": 250}
        ),
    ]
    totals, out = summarize_and_forward(events)
    assert totals == {"lidar": 1300}
    assert json.loads(out[0])["distance_cm"] == 1050
