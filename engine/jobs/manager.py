"""In-process manager for worker-process simulation jobs.

Design (ARCHITECTURE.md sec.3, "Job execution"):

- The GIL-bound RocketPy solve must never run in the API process, so each job
  runs in its own **worker process** (spawn context, cross-platform).
- Submit returns a ``job_id`` immediately; the worker streams **progress**
  events back over a queue; the final **result** is cached and retrievable.
- Jobs are **cancellable**: the worker process is terminated. A job
  submitted as *stoppable* is asked to stop instead, and returns what it
  has done so far as its result; asked a second time, it is terminated.
- Results are cached by a **spec hash**, so re-submitting an identical spec is
  served instantly without recomputation.

This manager is single-process (correct for the desktop sidecar, which is one
uvicorn process). A multi-worker hosted deployment would need a shared broker;
that is out of scope here and noted in PROGRESS.md.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from multiprocessing import get_context
from queue import Empty
from typing import Any, Callable, Optional

from engine.jobs.models import JobProgress, JobStatus, JobView


def spec_hash(spec: Any) -> str:
    """Stable SHA-256 over a JSON-canonicalizable spec."""
    canonical = json.dumps(
        spec, sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _job_entry(target, args, kwargs, out_queue):
    """Worker-process entrypoint (must be top-level so spawn can pickle it).

    ``target`` is called with a ``report(fraction, stage, message)`` callback
    that streams progress back to the parent over ``out_queue``.
    """

    def report(
        fraction: float,
        stage: str = "",
        message: Optional[str] = None,
        **counts: Optional[int],
    ):
        """``counts`` are ``done``, ``total`` and ``failed``, for a job made
        of many items."""
        out_queue.put(
            {
                "type": "progress",
                "fraction": float(fraction),
                "stage": stage,
                "message": message,
                **counts,
            }
        )

    try:
        result = target(*args, report=report, **kwargs)
        out_queue.put({"type": "result", "result": result})
    except BaseException as exc:  # noqa: BLE001 - surfaced as job error
        out_queue.put(
            {"type": "error", "error": f"{type(exc).__name__}: {exc}"}
        )


@dataclass
class _Job:
    job_id: str
    spec_hash: Optional[str]
    status: JobStatus = JobStatus.QUEUED
    progress: JobProgress = field(default_factory=JobProgress)
    result: Any = None
    error: Optional[str] = None
    cached: bool = False
    process: Any = None
    queue: Any = None
    cancel_requested: bool = False
    # Set to ask a stoppable job to stop and return what it has.
    stop: Any = None
    condition: threading.Condition = field(default_factory=threading.Condition)
    # (loop, asyncio.Queue) pairs for streaming subscribers
    subscribers: list = field(default_factory=list)

    def view(self) -> JobView:
        return JobView(
            job_id=self.job_id,
            status=self.status,
            progress=self.progress.model_copy(),
            spec_hash=self.spec_hash,
            cached=self.cached,
            error=self.error,
        )


class JobManager:
    def __init__(self):
        self._ctx = get_context("spawn")
        self._jobs: dict[str, _Job] = {}
        self._cache: dict[str, Any] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Submission
    # ------------------------------------------------------------------
    def submit(
        self,
        target: Callable,
        args: tuple = (),
        kwargs: Optional[dict] = None,
        *,
        hash_key: Optional[str] = None,
        stoppable: bool = False,
    ) -> JobView:
        """Submit ``target`` to a worker process, or serve a cached result.

        ``target`` must be an importable top-level callable accepting a
        keyword-only ``report`` callback. If ``hash_key`` matches a previously
        completed job, the cached result is attached and no process is spawned.
        A ``stoppable`` target also takes a keyword-only ``stop`` event: when
        it is set, the target stops early and returns what it has, which is
        not cached.
        """
        kwargs = kwargs or {}
        job_id = uuid.uuid4().hex

        with self._lock:
            cached_result = (
                self._cache.get(hash_key) if hash_key is not None else None
            )
            if hash_key is not None and hash_key in self._cache:
                job = _Job(
                    job_id=job_id,
                    spec_hash=hash_key,
                    status=JobStatus.COMPLETED,
                    progress=JobProgress(
                        fraction=1.0, stage="cached", message="cache hit"
                    ),
                    result=cached_result,
                    cached=True,
                )
                self._jobs[job_id] = job
                return job.view()

            job = _Job(job_id=job_id, spec_hash=hash_key)
            self._jobs[job_id] = job
            if stoppable:
                job.stop = self._ctx.Event()
                kwargs = {**kwargs, "stop": job.stop}
            out_queue = self._ctx.Queue()
            proc = self._ctx.Process(
                target=_job_entry,
                args=(target, args, kwargs, out_queue),
                daemon=True,
            )
            job.queue = out_queue
            job.process = proc

        proc.start()
        reader = threading.Thread(
            target=self._reader, args=(job,), daemon=True
        )
        reader.start()
        return job.view()

    # ------------------------------------------------------------------
    # Worker-output reader (one thread per running job)
    # ------------------------------------------------------------------
    def _reader(self, job: _Job):
        while True:
            if job.cancel_requested and not job.process.is_alive():
                self._finalize(
                    job, JobStatus.CANCELLED, error="Cancelled by user"
                )
                return
            try:
                msg = job.queue.get(timeout=0.1)
            except Empty:
                if not job.process.is_alive():
                    if job.cancel_requested:
                        self._finalize(
                            job,
                            JobStatus.CANCELLED,
                            error="Cancelled by user",
                        )
                    else:
                        self._finalize(
                            job,
                            JobStatus.FAILED,
                            error="Worker process exited without a result",
                        )
                    return
                continue

            kind = msg["type"]
            if kind == "progress":
                with job.condition:
                    job.status = JobStatus.RUNNING
                    job.progress = JobProgress(
                        fraction=msg["fraction"],
                        stage=msg["stage"] or "running",
                        message=msg["message"],
                        done=msg.get("done"),
                        total=msg.get("total"),
                        failed=msg.get("failed"),
                    )
                self._notify(job)
            elif kind == "result":
                stopped = job.stop is not None and job.stop.is_set()
                if job.spec_hash is not None and not stopped:
                    with self._lock:
                        self._cache[job.spec_hash] = msg["result"]
                with job.condition:
                    job.result = msg["result"]
                    # The counts of the last report stay: how many flights
                    # a study flew, and how many failed.
                    job.progress = job.progress.model_copy(
                        update={
                            "fraction": 1.0,
                            "stage": "done",
                            "message": None,
                        }
                    )
                self._finalize(job, JobStatus.COMPLETED)
                return
            elif kind == "error":
                self._finalize(job, JobStatus.FAILED, error=msg["error"])
                return

    def _finalize(
        self, job: _Job, status: JobStatus, error: Optional[str] = None
    ):
        with job.condition:
            job.status = status
            if error is not None:
                job.error = error
            job.condition.notify_all()
        self._notify(job)
        # best-effort process reap
        try:
            if job.process is not None:
                job.process.join(timeout=1)
        except Exception:  # pragma: no cover - defensive
            pass

    def _notify(self, job: _Job):
        view = job.view()
        for loop, q in list(job.subscribers):
            try:
                loop.call_soon_threadsafe(q.put_nowait, view)
            except RuntimeError:  # pragma: no cover - loop closed
                pass

    # ------------------------------------------------------------------
    # Queries / control
    # ------------------------------------------------------------------
    def get(self, job_id: str) -> Optional[JobView]:
        job = self._jobs.get(job_id)
        return job.view() if job else None

    def get_result(self, job_id: str) -> Any:
        job = self._jobs.get(job_id)
        if job is None or job.status is not JobStatus.COMPLETED:
            return None
        return job.result

    def cancel(self, job_id: str) -> Optional[JobView]:
        job = self._jobs.get(job_id)
        if job is None:
            return None
        if job.status.is_terminal:
            return job.view()
        if job.stop is not None and not job.stop.is_set():
            # Asked to stop: it returns what it has as its result.
            job.stop.set()
            return job.view()
        job.cancel_requested = True
        try:
            if job.process is not None and job.process.is_alive():
                job.process.terminate()
        except Exception:  # pragma: no cover - defensive
            pass
        return job.view()

    def wait(self, job_id: str, timeout: float = 30.0) -> Optional[JobView]:
        """Block until the job reaches a terminal state (test/CLI helper)."""
        job = self._jobs.get(job_id)
        if job is None:
            return None
        deadline = time.monotonic() + timeout
        with job.condition:
            while not job.status.is_terminal:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                job.condition.wait(remaining)
        return job.view()

    async def subscribe(self, job_id: str):
        """Async-iterate JobView snapshots until the job is terminal.

        Registers before seeding the current snapshot so no event is missed;
        duplicate identical snapshots are harmless.
        """
        job = self._jobs.get(job_id)
        if job is None:
            return
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()
        entry = (loop, q)
        job.subscribers.append(entry)
        try:
            q.put_nowait(job.view())  # seed current state
            while True:
                view = await q.get()
                yield view
                if view.status.is_terminal:
                    return
        finally:
            try:
                job.subscribers.remove(entry)
            except ValueError:  # pragma: no cover
                pass

    def shutdown(self):
        """Terminate every still-running worker (sidecar shutdown hook)."""
        for job in list(self._jobs.values()):
            try:
                if job.process is not None and job.process.is_alive():
                    job.process.terminate()
            except Exception:  # pragma: no cover - defensive
                pass
