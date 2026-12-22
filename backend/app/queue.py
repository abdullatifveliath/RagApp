"""Background jobs, run inside the API process.

Embedding a long PDF takes a while, so the upload request doesn't wait for it: it saves the
file, records the document as "queued", hands the job to this queue, and returns at once.
The frontend polls the document's status until it's "ready".

The jobs run on ONE background thread, one at a time. That keeps memory use flat, which
matters on a small free server (Render's free plan has 512 MB), and documents are still
processed in the order they were uploaded.

(An app with heavy traffic would run jobs in a separate worker process with a queue such as
Redis in between, so the API and the workers can be scaled separately.)
"""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Protocol

log = logging.getLogger(__name__)


class JobQueue(Protocol):
    def enqueue(self, func: Callable, *args) -> None: ...


class BackgroundQueue:
    def __init__(self):
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ingest")

    def enqueue(self, func: Callable, *args) -> None:
        self._pool.submit(self._run, func, args)

    @staticmethod
    def _run(func: Callable, args: tuple) -> None:
        try:
            func(*args)
        except Exception:  # a thread pool would otherwise swallow the error silently
            log.exception("Background job %s%r failed", func.__name__, args)


@lru_cache
def get_queue() -> JobQueue:
    return BackgroundQueue()
