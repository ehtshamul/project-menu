"""Background generation jobs with progress state for the UI.

Jobs are tracked per owner (e.g. per user) so two people generating at the
same time never see or block each other's work.
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

log = logging.getLogger(__name__)

DEFAULT_OWNER = "default"


@dataclass
class JobState:
    job_id: str
    kind: str = "exam"  # exam | document
    status: str = "running"  # running | done | error
    message: str = "Starting..."
    exam_id: str | None = None
    result: str | None = None
    error: str | None = None
    cancel_requested: bool = False
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )


_LOCK = threading.Lock()
_JOBS: dict[str, JobState] = {}


def current(owner: str = DEFAULT_OWNER) -> JobState | None:
    with _LOCK:
        return _JOBS.get(owner)


def is_running(owner: str = DEFAULT_OWNER) -> bool:
    job = current(owner)
    return bool(job and job.status == "running")


def consume(owner: str = DEFAULT_OWNER) -> None:
    """Forget the finished job once the UI has shown its outcome."""
    with _LOCK:
        _JOBS.pop(owner, None)


def request_cancel(owner: str = DEFAULT_OWNER) -> bool:
    """Ask the running job to stop at the next safe checkpoint."""
    with _LOCK:
        job = _JOBS.get(owner)
        if not job or job.status != "running":
            return False
        job.cancel_requested = True
        return True


def start(worker, kind: str = "exam", owner: str = DEFAULT_OWNER) -> JobState:
    """Run worker(progress) in a daemon thread: one job per owner."""
    with _LOCK:
        existing = _JOBS.get(owner)
        if existing and existing.status == "running":
            return existing
        state = JobState(job_id=uuid.uuid4().hex[:8], kind=kind)
        _JOBS[owner] = state
    thread = threading.Thread(
        target=_run, args=(state, worker), name=f"fpsc-job-{state.job_id}", daemon=True
    )
    thread.start()
    return state


def _run(state: JobState, worker) -> None:
    def progress(message: str) -> None:
        if state.cancel_requested:
            raise RuntimeError("Cancelled by user.")
        state.message = str(message)

    try:
        outcome = worker(progress)
        if isinstance(outcome, dict):
            state.kind = outcome.get("kind", state.kind)
            state.exam_id = outcome.get("exam_id")
            state.result = outcome.get("result")
            state.message = outcome.get("message") or "Finished."
            state.status = outcome.get("status", "done")
        else:
            state.exam_id = outcome
            if outcome:
                state.status = "done"
                state.message = f"Exam {outcome} is ready."
            else:
                state.status = "error"
                state.message = "No exam could be created."
    except Exception as exc:  # noqa: BLE001 - the message is shown in the UI
        state.status = "error"
        state.error = str(exc)
        state.message = f"Generation failed: {exc}"
        log.exception("Background generation failed")
