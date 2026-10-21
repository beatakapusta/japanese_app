"""Zadania w tle: start bez blokowania, jedno naraz, logi i błędy w jobie."""
import logging
import threading
import time
from dataclasses import dataclass

from japanese_app.jobs import BackgroundJob, JobRunner


@dataclass(kw_only=True)
class DemoJob(BackgroundJob):
    fail: bool = False


class DemoRunner(JobRunner[DemoJob]):
    logger_names = ("tests.demo",)

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def _execute(self, job: DemoJob) -> None:
        logging.getLogger("tests.demo").info("pracuje")
        self.release.wait(5)
        if job.fail:
            raise ValueError("coś poszło nie tak")


def wait(job):
    while job.status in ("pending", "running"):
        time.sleep(0.01)


def test_submit_returns_immediately_and_rejects_second_job():
    runner = DemoRunner()
    start = time.monotonic()
    job = runner._start(DemoJob())
    assert time.monotonic() - start < 0.5  # dawniej: zakleszczenie na zawsze
    try:
        runner._start(DemoJob())
        raise AssertionError("drugie zadanie powinno zostać odrzucone")
    except RuntimeError as exc:
        assert "trwa" in str(exc)
    runner.release.set()
    wait(job)
    assert job.status == "done" and runner.last_job is job
    assert any(entry["message"] == "pracuje" for entry in job.logs)


def test_error_is_stored_in_job():
    runner = DemoRunner()
    runner.release.set()
    job = runner._start(DemoJob(fail=True))
    wait(job)
    assert job.status == "error" and job.error == "coś poszło nie tak"
    assert job.public_state()["summary"]["duration"].endswith("s")
