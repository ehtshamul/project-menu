"""Background generation jobs: completion, errors and single-job guard."""

import time

from fpsc.ui import jobs


def _wait(predicate, timeout: float = 5.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_job_completes_with_exam_id():
    jobs.consume()
    seen = []

    def worker(progress):
        progress("half way")
        seen.append("progress")
        return "EXAM-123"

    jobs.start(worker)
    assert _wait(lambda: jobs.current().status != "running")
    final = jobs.current()
    assert final.status == "done"
    assert final.exam_id == "EXAM-123"
    assert seen == ["progress"]
    jobs.consume()


def test_job_error_is_reported():
    jobs.consume()

    def worker(progress):
        raise RuntimeError("boom")

    jobs.start(worker)
    assert _wait(lambda: jobs.current().status == "error")
    assert "boom" in jobs.current().message
    jobs.consume()


def test_only_one_job_runs_at_a_time():
    jobs.consume()

    def slow(progress):
        time.sleep(0.3)
        return "EXAM-A"

    first = jobs.start(slow)
    second = jobs.start(lambda progress: "EXAM-B")
    assert first.job_id == second.job_id
    assert _wait(lambda: jobs.current().status != "running")
    assert jobs.current().exam_id == "EXAM-A"
    jobs.consume()


def test_jobs_are_isolated_per_session():
    jobs.consume("session-a")
    jobs.consume("session-b")

    def slow(progress):
        time.sleep(0.2)
        return "EXAM-A"

    first = jobs.start(slow, "session-a")
    second = jobs.start(lambda progress: "EXAM-B", "session-b")
    assert first.job_id != second.job_id
    assert _wait(lambda: jobs.current("session-b").status == "done")
    assert jobs.current("session-b").exam_id == "EXAM-B"
    assert _wait(lambda: jobs.current("session-a").status == "done")
    assert jobs.current("session-a").exam_id == "EXAM-A"
    jobs.consume("session-a")
    jobs.consume("session-b")
