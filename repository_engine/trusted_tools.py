"""Bounded output/timeout for explicitly trusted tool inspection only.

This is not a security sandbox. No untrusted build commands are accepted here.
On POSIX the child starts a process group so timeout/overflow kills descendants
that have not escaped the group; Windows only guarantees direct child cleanup.
"""
import math
import os
import signal
import subprocess
import threading
import time
from io import BytesIO


def run(argv, *, cwd, env=None, timeout=30, max_output=16*1024*1024):
    if not 0 < timeout <= 120 or not 0 < max_output <= 64 * 1024 * 1024:
        raise ValueError("invalid trusted tool limits")
    streams = [BytesIO(), BytesIO()]
    code = stream(argv, cwd=cwd, env=env, timeout=timeout, max_output=max_output,
                  consume=lambda index, data: streams[index].write(data))
    return subprocess.CompletedProcess(argv, code, streams[0].getvalue(), streams[1].getvalue())


class OutputLimitExceeded(ValueError):
    """The combined stdout and stderr budget was exhausted."""


def stream(argv, *, timeout, max_output, consume, cwd=None, env=None, idle=False):
    """Bound both streams together. In idle mode, output restarts the timer."""
    if not math.isfinite(timeout) or timeout <= 0 or type(max_output) is not int or max_output <= 0:
        raise ValueError("invalid stream limits")
    process = subprocess.Popen(
        argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, start_new_session=os.name == "posix",
    )
    lock = threading.Lock()
    ready = threading.Event()
    deadline = time.monotonic() + timeout
    total = finished = 0
    errors = []

    def reader(pipe, index):
        nonlocal total, finished, deadline
        try:
            with pipe:
                while data := pipe.read1(65536):
                    with lock:
                        total += len(data)
                        if total > max_output:
                            raise OutputLimitExceeded("trusted tool output budget exceeded")
                        if idle:
                            deadline = time.monotonic() + timeout
                    consume(index, data)
        except BaseException as exc:
            with lock:
                errors.append(exc)
        finally:
            with lock:
                finished += 1
                if errors or finished == 2:
                    ready.set()

    threads = []
    try:
        for index, pipe in enumerate((process.stdout, process.stderr)):
            thread = threading.Thread(target=reader, args=(pipe, index), daemon=True)
            thread.start()
            threads.append(thread)
        while not ready.wait(max(0, deadline - time.monotonic())):
            # A reader may have extended the deadline while the caller slept.
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(argv, timeout)
        if errors:
            raise errors[0]
        return process.wait(timeout=max(0, deadline - time.monotonic()))
    except BaseException:
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            elif process.poll() is None:
                process.kill()
        except (ProcessLookupError, PermissionError):   # macOS answers EPERM for a group whose processes have ended
            if process.poll() is None:
                process.kill()
        process.wait(timeout=5)
        raise
    finally:
        # An escaped descendant might hold a pipe open. Readers own their pipes.
        for thread in threads:
            thread.join(timeout=1)
