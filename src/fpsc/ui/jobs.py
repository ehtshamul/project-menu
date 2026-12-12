"""Background generation jobs with progress state for the UI.

The Gradio callback starts a job and returns immediately; the page's one-second
Timer polls the job state, so a dropped browser stream can never lose the work.

Jobs are keyed by session id: two browser sessions can never see or overwrite
each other's job. Within one process this registry is thread-safe; a multi-worker
deployment would need the registry backed by the database instead.
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

log = logging.getLogger(__name__)

DEFAULT_SESSION = "default"
MAX_JOBS = 50


@dataclass
class JobState:
    job_id: str
    session_id: str = DEFAULT_SESSION
    status: str = "running"  # running | done | error
    message: str = "Starting..."
    exam_id: str | None = None
    error: str | None = None
    topic: str = ""
    requested: int = 0
    generated: int = 0
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    finished_at: str | None = None


_LOCK = threading.Lock()
_JOBS: dict[str, JobState] = {}


def current(session_id: str = DEFAULT_SESSION) -> JobState | None:
    with _LOCK:
        return _JOBS.get(session_id)


def is_running(session_id: str = DEFAULT_SESSION) -> bool:
    job = current(session_id)
    return bool(job and job.status == "running")


def consume(session_id: str = DEFAULT_SESSION) -> None:
    """Forget the finished job once the UI has shown its outcome."""
    with _LOCK:
        _JOBS.pop(session_id, None)


def _trim_locked() -> None:
    finished = [key for key, job in _JOBS.items() if job.status != "running"]
    while len(_JOBS) > MAX_JOBS and finished:
        _JOBS.pop(finished.pop(0), None)


def start(worker, session_id: str = DEFAULT_SESSION) -> JobState:
    """Run worker(progress) in a daemon thread. One job per session."""
    with _LOCK:
        existing = _JOBS.get(session_id)
        if existing and existing.status == "running":
            return existing
        state = JobState(job_id=uuid.uuid4().hex[:8], session_id=session_id)
        _JOBS[session_id] = state
        _trim_locked()
    thread = threading.Thread(
        target=_run, args=(state, worker), name=f"fpsc-job-{state.job_id}", daemon=True
    )
    thread.start()
    return state


def _run(state: JobState, worker) -> None:
    def progress(message: str) -> None:
        state.message = str(message)

    try:
        exam_id = worker(progress)
        state.exam_id = exam_id
        if exam_id:
            state.status = "done"
            state.message = f"Exam {exam_id} is ready."
        else:
            state.status = "error"
            state.message = "No exam could be created."
    except Exception as exc:  # noqa: BLE001 - the message is shown in the UI
        state.status = "error"
        state.error = str(exc)
        state.message = f"Generation failed: {exc}"
        log.exception("Background generation failed")
    finally:
        state.finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
