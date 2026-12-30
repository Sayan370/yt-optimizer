"""Persistent local scheduler using APScheduler for delayed YouTube publishing."""
import logging
from datetime import datetime, timezone
from typing import Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.date import DateTrigger
from .. import db
from ..models.channel import resolve_channel
from .youtube_publisher import YouTubePublisher

logger = logging.getLogger(__name__)

_scheduler: Optional[BackgroundScheduler] = None


def _execute_scheduled_publish(job_id: str) -> None:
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
