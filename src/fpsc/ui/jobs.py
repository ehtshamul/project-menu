"""Background generation jobs with progress state for the UI.

The Gradio callback starts a job and returns immediately; the page's one-second
Timer polls the job state, so a dropped browser stream can never lose the work.
"""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

log = logging.getLogger(__name__)


@dataclass
class JobState:
    job_id: str
    status: str = "running"  # running | done | error
    message: str = "Starting..."
    exam_id: str | None = None
    error: str | None = None
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )


_LOCK = threading.Lock()
_CURRENT: JobState | None = None


def current() -> JobState | None:
    with _LOCK:
        return _CURRENT


def is_running() -> bool:
    job = current()
    return bool(job and job.status == "running")


def consume() -> None:
    """Forget the finished job once the UI has shown its outcome."""
    global _CURRENT
    with _LOCK:
        _CURRENT = None


def start(worker) -> JobState:
    """Run worker(progress) in a daemon thread. One job at a time."""
    global _CURRENT
    with _LOCK:
        if _CURRENT and _CURRENT.status == "running":
            return _CURRENT
        state = JobState(job_id=uuid.uuid4().hex[:8])
        _CURRENT = state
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
