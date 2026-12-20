"""In-memory leased job store with stale-worker overwrite vulnerability."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Job:
    job_id: str
    payload: str
    status: str = "queued"  # queued | leased | completed | failed
    lease_owner: str | None = None
    lease_expires_at: float = 0.0
    fence_token: int = 0
    result: str | None = None


class StaleLeaseError(RuntimeError):
    """Raised when a worker attempts to renew, complete, or fail with a stale lease."""


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}

    def enqueue(self, job_id: str, payload: str) -> Job:
        job = Job(job_id=job_id, payload=payload)
        self._jobs[job_id] = job
        return job

    def get(self, job_id: str) -> Job:
        return self._jobs[job_id]

    def claim(self, worker_id: str, now: float, lease_seconds: float = 10.0) -> Job | None:
        for job in self._jobs.values():
            if job.status == "queued" or (job.status == "leased" and job.lease_expires_at <= now):
                job.status = "leased"
                job.lease_owner = worker_id
                job.lease_expires_at = now + lease_seconds
                # BUG: fence_token never incremented; stale workers aren't distinguished
                return job
        return None

    def renew(
        self,
        job_id: str,
        worker_id: str,
        now: float,
        lease_seconds: float = 10.0,
        fence_token: int | None = None,
    ) -> float:
        _ = fence_token
        job = self._jobs[job_id]
        # BUG: allows expired or stolen leases to renew!
        job.lease_owner = worker_id
        job.lease_expires_at = now + lease_seconds
        return job.lease_expires_at

    def complete(
        self,
        job_id: str,
        worker_id: str,
        result: str,
        now: float = 0.0,
        fence_token: int | None = None,
    ) -> None:
        _ = (worker_id, now, fence_token)
        job = self._jobs[job_id]
        # BUG: blindly overwrites job result even if another worker reclaimed or completed it
        job.status = "completed"
        job.result = result

    def fail(
        self,
        job_id: str,
        worker_id: str,
        reason: str,
        now: float = 0.0,
        fence_token: int | None = None,
    ) -> None:
        _ = (worker_id, now, fence_token)
        job = self._jobs[job_id]
        job.status = "failed"
        job.result = reason
