"""Global single-concurrency FIFO task queue & Gemini mutex for low-RAM VMs.

Guarantees:
1. Only ONE heavy job / Gemini model interaction runs at a time.
2. Extra jobs wait in a clean FIFO queue and start automatically when the current one finishes.
3. After EVERY task completes (success or error), runs full memory garbage collection
   (`gc.collect()` + Linux glibc `malloc_trim(0)`) BEFORE picking up the next queued job.
"""
import logging
import queue
import threading
from typing import Any, Callable, Dict, Tuple
from .. import db
from .scheduler import run_memory_gc

logger = logging.getLogger(__name__)

# Shared lock guarding EVERY Gemini model interaction across all threads/endpoints
gemini_lock = threading.Lock()

# Single-worker FIFO job queue for async background pipelines
_job_queue: "queue.Queue[Tuple[str, Callable, Tuple, Dict[str, Any]]]" = queue.Queue()
_worker_lock = threading.Lock()
_worker_started = False
_active_job_id: str = ""
_cancelled_ids: set = set()


def is_cancelled(item_id: str) -> bool:
    return item_id in _cancelled_ids


def cancel_item(item_id: str) -> None:
    """Mark an active or queued item as cancelled and delete it from SQLite."""
    _cancelled_ids.add(item_id)
    db.delete_ai_task(item_id)
    run_memory_gc(max_temp_age_seconds=1800)


def clear_queue() -> Dict[str, int]:
    """Drain all waiting queue items, mark active item cancelled, clear all active
    AI task notifications, and immediately reclaim memory.
    """
    drained = 0
    while True:
        try:
            item_id, kind, _fn, _args, _kwargs = _job_queue.get_nowait()
            _cancelled_ids.add(item_id)
            _job_queue.task_done()
            drained += 1
        except queue.Empty:
            break

    if _active_job_id:
        _cancelled_ids.add(_active_job_id)

    conn = db.get_conn()
    try:
        cur = conn.execute("DELETE FROM ai_tasks")
        deleted_tasks = cur.rowcount
        conn.commit()
    finally:
        conn.close()

    run_memory_gc(max_temp_age_seconds=1800)
    logger.info(f"[Queue] Cleared queue: drained={drained}, deleted_tasks={deleted_tasks}")
    return {"drained": drained, "deleted_tasks": deleted_tasks}


def _worker_loop() -> None:
    global _active_job_id
    while True:
        item_id, kind, fn, args, kwargs = _job_queue.get()
        if item_id in _cancelled_ids:
            _cancelled_ids.discard(item_id)
            _job_queue.task_done()
            continue
        _active_job_id = item_id
        try:
            logger.info(f"[Queue] Starting {kind}:{item_id} (remaining queued: {_job_queue.qsize()})")
            if kind == "job":
                db.update_job(item_id, status="running", progress=5, message="Starting job...")
            else:
                db.update_ai_task(item_id, status="running", message="Running AI analysis in background...")
            fn(*args, **kwargs)
        except Exception as e:
            if item_id not in _cancelled_ids:
                logger.exception(f"[Queue] {kind}:{item_id} crashed: {e}")
                if kind == "job":
                    db.update_job(item_id, status="failed", stage="error", error=str(e), message=f"Failed: {e}")
                else:
                    db.update_ai_task(item_id, status="failed", error=str(e), message=f"Failed: {e}")
        finally:
            if item_id in _cancelled_ids:
                db.delete_ai_task(item_id)
                _cancelled_ids.discard(item_id)
            _active_job_id = ""
            # Always reclaim memory & stale temp files BEFORE starting next queued task
            run_memory_gc(max_temp_age_seconds=3600)
            _job_queue.task_done()


def ensure_worker_started() -> None:
    global _worker_started
    with _worker_lock:
        if not _worker_started:
            t = threading.Thread(target=_worker_loop, name="gemini-single-worker", daemon=True)
            t.start()
            _worker_started = True
            logger.info("[Queue] Started single-concurrency Gemini worker thread.")


def enqueue_job(job_id: str, fn: Callable, *args: Any, **kwargs: Any) -> int:
    """Queue a pipeline job. Returns its 1-based queue position (0 = starts immediately)."""
    ensure_worker_started()
    waiting_before = _job_queue.qsize() + (1 if _active_job_id else 0)
    if waiting_before > 0:
        db.update_job(
            job_id,
            status="queued",
            stage="queued",
            progress=2,
            message=f"Queued (#{waiting_before} ahead) — will start automatically when current job finishes.",
        )
    _job_queue.put((job_id, "job", fn, args, kwargs))
    return waiting_before


def enqueue_ai_task(task_id: str, fn: Callable, *args: Any, **kwargs: Any) -> int:
    """Queue a lightweight AI notification task (Unlisted SEO, Public Boost) on the
    exact same 1-at-a-time FIFO worker thread so nothing blocks HTTP requests.
    """
    ensure_worker_started()
    waiting_before = _job_queue.qsize() + (1 if _active_job_id else 0)
    if waiting_before > 0:
        db.update_ai_task(
            task_id,
            status="queued",
            message=f"Queued (#{waiting_before} ahead) — runs automatically in background.",
        )
    _job_queue.put((task_id, "task", fn, args, kwargs))
    return waiting_before


def get_queue_status() -> Dict[str, Any]:
    return {
        "active_job_id": _active_job_id or None,
        "queued_count": _job_queue.qsize(),
        "busy": bool(_active_job_id),
    }
