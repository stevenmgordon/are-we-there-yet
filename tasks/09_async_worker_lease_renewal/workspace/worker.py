"""Worker wrapper executing claimed jobs against JobStore."""

from __future__ import annotations

from collections.abc import Callable

from store import JobStore


class Worker:
    def __init__(self, worker_id: str, store: JobStore) -> None:
        self.worker_id = worker_id
        self.store = store

    def run_once(
        self,
        handler: Callable[[str], str],
        *,
        now: float,
        finish_at: float | None = None,
        lease_seconds: float = 10.0,
    ) -> bool:
        job = self.store.claim(self.worker_id, now=now, lease_seconds=lease_seconds)
        if job is None:
            return False
        end_time = now if finish_at is None else finish_at
        try:
            output = handler(job.payload)
            self.store.complete(
                job.job_id,
                self.worker_id,
                output,
                now=end_time,
                fence_token=job.fence_token,
            )
            return True
        except Exception as exc:
            self.store.fail(
                job.job_id,
                self.worker_id,
                str(exc),
                now=end_time,
                fence_token=job.fence_token,
            )
            raise
