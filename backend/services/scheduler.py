"""Persistent local scheduler using APScheduler for delayed YouTube publishing
and periodic memory/temp-file garbage collection on small VMs.
"""
import ctypes
import gc
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from .. import db
from ..config import CLIPS_DIR, THUMBNAILS_DIR
from ..models.channel import resolve_channel
from .youtube_publisher import YouTubePublisher

logger = logging.getLogger(__name__)

_scheduler: Optional[BackgroundScheduler] = None


def run_memory_gc(max_temp_age_seconds: int = 3600) -> Dict[str, int]:
    """Reclaim Python heap memory (plus Linux glibc malloc_trim) and delete stale temp files."""
    collected = gc.collect()

    # Ask Linux glibc allocator to return freed pages to the OS
    try:
        libc = ctypes.CDLL("libc.so.6")
        if hasattr(libc, "malloc_trim"):
            libc.malloc_trim(0)
    except Exception:
        pass

    removed_tmp = 0
    cutoff = time.time() - max_temp_age_seconds
    for folder in (CLIPS_DIR, THUMBNAILS_DIR):
        if not folder.exists():
            continue
        for f in folder.glob("tmp_*"):
            try:
                if f.is_file() and f.stat().st_mtime < cutoff:
                    f.unlink()
                    removed_tmp += 1
            except Exception:
                pass

    logger.info(f"GC complete: collected={collected} objects, removed_tmp={removed_tmp} file(s).")
    return {"collected_objects": collected, "removed_temp_files": removed_tmp}


def _execute_scheduled_publish(job_id: str) -> None:
    """Enqueue scheduled publish into the global single-worker FIFO queue so
    multi-channel schedules NEVER overlap or mix — strictly 1 task at a time.
    """
    from .task_queue import enqueue_job

    enqueue_job(job_id, _run_scheduled_publish_worker, job_id)


def _run_scheduled_publish_worker(job_id: str) -> None:
    job = db.get_job(job_id)
    if not job:
        return
    if job.get("publish_status") != "scheduled":
        return

    meta = job.get("metadata") or {}
    channel = resolve_channel(job["channel_id"])
    publisher = YouTubePublisher(channel_id=job["channel_id"])
    db.update_job(job_id, publish_status="publishing", message="Publishing scheduled Short to YouTube...")
    try:
        res = publisher.publish_short(
            video_path=job["video_path"],
            title=meta.get("title", job["topic"]),
            description=meta.get("description", ""),
            tags=meta.get("tags", []),
            hashtags=meta.get("hashtags", ["#shorts"]),
            category_id=channel.youtube_category_id,
            privacy_status=job.get("privacy_status", "public"),
            thumbnail_path=job.get("thumbnail_path"),
            pinned_comment=meta.get("pinned_comment"),
        )
        cleaned_note = ""
        if not res["simulated"]:
            from .video_stitcher import cleanup_job_media
            removed = cleanup_job_media(job)
            cleaned_note = f" (Auto-deleted {removed} local file(s) after upload.)"

        db.update_job(
            job_id,
            status="completed",
            stage="done",
            progress=100,
            publish_status="published" if not res["simulated"] else "published_sim",
            video_path=None if not res["simulated"] else job.get("video_path"),
            video_url=None if not res["simulated"] else job.get("video_url"),
            thumbnail_path=None if not res["simulated"] else job.get("thumbnail_path"),
            youtube_video_id=res.get("video_id"),
            youtube_url=res.get("youtube_url"),
            message=res["message"] + cleaned_note,
        )
    except Exception as e:
        logger.error(f"Scheduled publish failed for {job_id}: {e}")
        db.update_job(job_id, publish_status="failed", error=str(e), message=f"Publish failed: {e}")


def get_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler(timezone=timezone.utc)
        _scheduler.start()
        restore_pending_schedules()
        # Periodic memory & stale temp-file GC every 30 minutes
        _scheduler.add_job(
            run_memory_gc,
            trigger=IntervalTrigger(minutes=30),
            id="periodic_memory_gc",
            replace_existing=True,
        )
    return _scheduler


def restore_pending_schedules() -> None:
    """Re-register local scheduled jobs on server startup."""
    if _scheduler is None:
        return
    now = datetime.now(timezone.utc)
    for job in db.list_scheduled_jobs():
        if job.get("publish_status") == "scheduled" and job.get("scheduled_at"):
            try:
                dt = datetime.fromisoformat(job["scheduled_at"].replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt > now:
                    _scheduler.add_job(
                        _execute_scheduled_publish,
                        trigger=DateTrigger(run_date=dt),
                        args=[job["id"]],
                        id=f"publish_{job['id']}",
                        replace_existing=True,
                    )
            except Exception as e:
                logger.warning(f"Could not restore schedule for {job['id']}: {e}")


def schedule_local_publish(job_id: str, run_at_iso: str) -> None:
    sched = get_scheduler()
    dt = datetime.fromisoformat(run_at_iso.strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    sched.add_job(
        _execute_scheduled_publish,
        trigger=DateTrigger(run_date=dt),
        args=[job_id],
        id=f"publish_{job_id}",
        replace_existing=True,
    )


def cancel_local_publish(job_id: str) -> None:
    if _scheduler is None:
        return
    try:
        _scheduler.remove_job(f"publish_{job_id}")
    except Exception:
        pass
