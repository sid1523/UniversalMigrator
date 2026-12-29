"""How many programs one test may build at once.

Under pytest-xdist every worker process opens its own thread pools. Without a
limit, 16 workers with pools of 4 to 12 start far more compilers than the
machine has cores, and memory runs out before the processor does.
"""
from __future__ import annotations

import os


def pool_size(wanted: int) -> int:
    """``wanted`` threads, or this worker's share of the cores (at least two) if that is less."""
    share = (os.cpu_count() or 4) // int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    return min(wanted, max(2, share))
