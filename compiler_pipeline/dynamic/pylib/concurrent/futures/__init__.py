"""Pools whose tasks run to their end when they are submitted: one of the orders that Python allows."""
from _umig import trap
from threading import Thread, _never, _run

FIRST_COMPLETED, FIRST_EXCEPTION, ALL_COMPLETED = "FIRST_COMPLETED", "FIRST_EXCEPTION", "ALL_COMPLETED"


class CancelledError(Exception):
    pass


class InvalidStateError(Exception):
    pass


class BrokenExecutor(RuntimeError):
    pass


class Future:
    def __init__(self):
        self._done = False
        self._value = None
        self._error = None
        self._calls = []

    def set_result(self, value):
        self._value = value
        self._finish()

    def set_exception(self, error):
        self._error = error
        self._finish()

    def _finish(self):
        self._done = True
        for f in self._calls:
            f(self)

    def result(self, timeout=None):
        self._wait(timeout)
        if self._error is not None:
            raise self._error
        return self._value

    def exception(self, timeout=None):
        self._wait(timeout)
        return self._error

    def _wait(self, timeout):
        if not self._done:
            if timeout is None:
                _never("a result")
            raise TimeoutError

    def add_done_callback(self, f):
        if self._done:
            f(self)
        else:
            self._calls.append(f)

    def done(self):
        return self._done

    def running(self):
        return False

    def cancelled(self):
        return False

    def cancel(self):
        return False


class Executor:
    _made = 0

    def __init__(self, max_workers=None, thread_name_prefix="", initializer=None, initargs=()):
        if max_workers is not None and max_workers <= 0:
            raise ValueError("max_workers must be greater than 0")
        if initializer is not None:
            trap("the initializer of a pool")
        self._name = thread_name_prefix or f"ThreadPoolExecutor-{Executor._made}"
        if not thread_name_prefix:
            Executor._made += 1
        self._down = False
        self._thread = None

    def submit(self, fn, /, *args, **kwargs):
        if self._down:
            raise RuntimeError("cannot schedule new futures after shutdown")
        f = Future()
        if self._thread is None:  # a worker that is free takes the next task, and it is always free here
            self._thread = Thread(name=self._name + "_0")

        def task():
            try:
                value = fn(*args, **kwargs)
            except BaseException as e:
                f.set_exception(e)
            else:
                f.set_result(value)

        _run(self._thread, task)
        return f

    def map(self, fn, *iterables, timeout=None, chunksize=1):
        futures = [self.submit(fn, *args) for args in zip(*iterables)]

        def results():
            for f in futures:
                yield f.result()

        return results()

    def shutdown(self, wait=True, *, cancel_futures=False):
        self._down = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.shutdown()
        return False


class ThreadPoolExecutor(Executor):
    pass


class ProcessPoolExecutor(Executor):
    def __init__(self, *args, **kwargs):
        trap("a pool of processes")


def as_completed(fs, timeout=None):
    yield from list(dict.fromkeys(fs))


def wait(fs, timeout=None, return_when=ALL_COMPLETED):
    from collections import namedtuple
    return namedtuple("DoneAndNotDoneFutures", "done not_done")({f for f in fs if f.done()}, {f for f in fs if not f.done()})
