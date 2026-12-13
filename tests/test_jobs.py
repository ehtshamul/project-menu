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


def test_jobs_are_isolated_per_owner():
    jobs.consume("a")
    jobs.consume("b")

    def slow(progress):
        time.sleep(0.2)
        return {"message": "a done", "status": "done"}

    job_a = jobs.start(slow, owner="a")
    job_b = jobs.start(lambda progress: {"message": "b done", "status": "done"}, owner="b")
    assert job_a.job_id != job_b.job_id
    assert _wait(lambda: jobs.current("b") and jobs.current("b").status == "done")
    assert jobs.current("a").status == "running"
    assert _wait(lambda: jobs.current("a").status == "done")
    jobs.consume("a")
    jobs.consume("b")
