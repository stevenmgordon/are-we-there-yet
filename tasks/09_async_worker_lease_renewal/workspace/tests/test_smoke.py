from store import JobStore
from worker import Worker


def test_happy_path_worker_completes_job() -> None:
    store = JobStore()
    store.enqueue("j1", "hello")
    w = Worker("w1", store)
    assert w.run_once(str.upper, now=1.0, finish_at=2.0) is True
    job = store.get("j1")
    assert job.status == "completed"
    assert job.result == "HELLO"
