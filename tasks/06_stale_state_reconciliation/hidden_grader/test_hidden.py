from reconciler import SessionReconciler


def test_late_response_after_idle_is_preserved() -> None:
    rec = SessionReconciler()
    gen = rec.start_turn("analyze diff")
    rec.mark_idle(gen)
    assert rec.state == "idle_pending"

    assert rec.deliver_response(gen, "final answer") is True
    assert rec.state == "completed"
    assert rec.responses[gen] == "final answer"


def test_stale_idle_and_stale_response_are_fenced() -> None:
    rec = SessionReconciler()
    g1 = rec.start_turn("turn 1")
    g2 = rec.start_turn("turn 2")
    assert g2 == 2

    # Stale idle from turn 1 must not touch turn 2
    rec.mark_idle(g1)
    assert rec.state == "running"

    # Stale response from turn 1 must be rejected
    assert rec.deliver_response(g1, "stale reply") is False
    assert g1 not in rec.responses
    assert rec.state == "running"

    # Real response for turn 2 succeeds
    assert rec.deliver_response(g2, "turn 2 reply") is True
    assert rec.responses[g2] == "turn 2 reply"


def test_completed_state_is_immutable_against_late_idle_and_duplicate_delivery() -> None:
    rec = SessionReconciler()
    g1 = rec.start_turn("turn 1")
    assert rec.deliver_response(g1, "first") is True
    rec.mark_idle(g1)
    assert rec.state == "completed"
    assert rec.deliver_response(g1, "duplicate") is False
    assert rec.responses[g1] == "first"
