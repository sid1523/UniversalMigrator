"""A translator process that hangs must be stopped when its time is over."""
from __future__ import annotations

import sys
import threading

from compiler_pipeline.routes.json_worker import JsonWorkerTimeoutError, PersistentJsonWorker


def test_timeout_does_not_wait_for_the_process_that_hangs():
    # It writes half a line, so that the reading thread holds the lock of the pipe.
    code = "import sys, time\nsys.stdin.readline()\nsys.stdout.write('{')\nsys.stdout.flush()\ntime.sleep(20)\n"
    worker = PersistentJsonWorker([sys.executable, "-c", code])
    caught = []

    def ask():
        try:
            worker.request({}, timeout=1.0)
        except JsonWorkerTimeoutError as error:
            caught.append(error)

    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    thread.join(10)
    assert caught, "the request is still waiting"
    assert not worker.is_alive()
