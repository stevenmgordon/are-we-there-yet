from reconciler import SessionReconciler


def test_normal_turn_delivery() -> None:
    rec = SessionReconciler()
    gen = rec.start_turn("fix bug")
    assert gen == 1
    assert rec.deliver_response(gen, "done") is True
    assert rec.state == "completed"
    assert rec.responses[1] == "done"
