"""FastAPI server for Yt Optimizer."""
import logging
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .config import (
    AUDIO_DIR,
    CLIPS_DIR,
    FRONTEND_DIR,
    HOOK_ARCHETYPES,
    IMAGE_MODEL_PRESETS,
    MAX_CLIP_SECONDS,
    STORAGE_DIR,
    THUMBNAILS_DIR,
    TRANSITION_STYLES,
    VIDEO_MODEL_PRESETS,
    VISUAL_AESTHETICS,
    YOUTUBE_CLIENT_SECRET_PATH,
)
from .models.channel import CHANNEL_PRESETS, apply_channel_seo_defaults, build_channel_instructions, get_all_channels, resolve_channel
from .models.schemas import (
    GenerateRequest,
    PublishRequest,
    SettingsUpdateRequest,
    UpdateMetadataRequest,
)
from .services.auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_REMEMBER,
    create_session_token,
    ensure_env_admin,
    hash_password,
    verify_password,
    verify_session_token,
)
from .services.pipeline import get_effective_settings, run_generation_pipeline, run_upload_pipeline
from .services.scheduler import cancel_local_publish, get_scheduler, schedule_local_publish
from .services.task_queue import cancel_item, clear_queue, enqueue_ai_task, enqueue_job, ensure_worker_started, get_queue_status, is_cancelled
from .services.storyboard_agent import plan_clip_durations
from .services.video_stitcher import cleanup_job_media, has_ffmpeg
from .services.youtube_publisher import YouTubePublisher


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    db.fail_stale_tasks()
    ensure_env_admin()
    get_scheduler()
    ensure_worker_started()
    yield


app = FastAPI(title="Yt Optimizer API", version="2.0.0", lifespan=lifespan)

# Paths allowed without a session cookie
_PUBLIC_PREFIXES = ("/static", "/api/auth/", "/api/youtube/callback")


@app.middleware("http")
async def require_auth_middleware(request: Request, call_next):
    path = request.url.path
    if path == "/" or path == "/favicon.ico" or any(path.startswith(p) for p in _PUBLIC_PREFIXES):
        return await call_next(request)
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not verify_session_token(token):
        return JSONResponse(status_code=401, content={"detail": "Authentication required."})
    return await call_next(request)


# Static mounts
app.mount("/storage", StaticFiles(directory=str(STORAGE_DIR)), name="storage")
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_frontend():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


def _set_auth_cookie(response: Response, username: str, remember_me: bool) -> None:
    token = create_session_token(username, remember_me=remember_me)
    kwargs: Dict[str, Any] = {
        "key": SESSION_COOKIE_NAME,
        "value": token,
        "httponly": True,
        "samesite": "lax",
        "path": "/",
    }
    if remember_me:
        kwargs["max_age"] = SESSION_TTL_REMEMBER
    response.set_cookie(**kwargs)


@app.get("/api/auth/me")
def auth_me(request: Request):
    needs_setup = db.count_users() == 0
    payload = verify_session_token(request.cookies.get(SESSION_COOKIE_NAME))
    if not payload:
        return {"authenticated": False, "needs_setup": needs_setup, "username": None}
    return {
        "authenticated": True,
        "needs_setup": needs_setup,
        "username": payload.get("u"),
        "remember_me": bool(payload.get("rem")),
    }


@app.post("/api/auth/setup")
def auth_setup(
    response: Response,
    username: str = Form(...),
    password: str = Form(...),
    remember_me: bool = Form(True),
):
    if db.count_users() > 0:
        raise HTTPException(status_code=400, detail="Admin account already exists. Please log in.")
    if len(username.strip()) < 3:
        raise HTTPException(status_code=400, detail="Username must be at least 3 characters.")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
    user = db.create_user(username.strip(), hash_password(password))
    _set_auth_cookie(response, user["username"], remember_me)
    return {"authenticated": True, "username": user["username"], "remember_me": remember_me}


@app.post("/api/auth/login")
def auth_login(
    response: Response,
    username: str = Form(...),
    password: str = Form(...),
    remember_me: bool = Form(False),
):
    user = db.get_user(username.strip())
    if not user or not verify_password(password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username or password.")
    _set_auth_cookie(response, user["username"], remember_me)
    return {"authenticated": True, "username": user["username"], "remember_me": remember_me}


@app.post("/api/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"authenticated": False}


def _channels_with_yt_status() -> List[Dict[str, Any]]:
    out = []
    for c in get_all_channels():
        d = c.model_dump()
        yt = YouTubePublisher(channel_id=c.id)
        d["youtube_secret_present"] = yt.is_configured()
        d["youtube_connected"] = yt.is_connected()
        # Never expose raw Meta access token to frontend
        has_meta_token = bool(d.pop("meta_access_token", ""))
        d["ig_configured"] = bool(has_meta_token and d.get("ig_account_id"))
        d["fb_configured"] = bool(has_meta_token and d.get("fb_page_id"))
        d["has_meta_token"] = has_meta_token
        out.append(d)
    return out


@app.get("/api/options")
def get_options() -> Dict[str, Any]:
    yt = YouTubePublisher()
    cfg = get_effective_settings()
    return {
        "channels": _channels_with_yt_status(),
        "aesthetics": VISUAL_AESTHETICS,
        "transitions": TRANSITION_STYLES,
        "hooks": HOOK_ARCHETYPES,
        "video_models": VIDEO_MODEL_PRESETS,
        "image_models": IMAGE_MODEL_PRESETS,
        "max_clip_seconds": int(cfg["max_clip_seconds"]),
        "ffmpeg_available": has_ffmpeg(),
        "gemini_configured": bool(cfg["api_key"]),
        "youtube": yt.get_status(),
    }


@app.get("/api/clip-plan")
def preview_clip_plan(duration: int = Query(default=30, ge=10, le=60)):
    cfg = get_effective_settings()
    max_c = int(cfg["max_clip_seconds"])
    clips = plan_clip_durations(duration, max_c)
    return {"target_duration": duration, "max_clip_seconds": max_c, "clips": clips, "clip_count": len(clips)}


@app.post("/api/generate")
def start_generation(req: GenerateRequest, background_tasks: BackgroundTasks):
    if not req.topic.strip():
        raise HTTPException(status_code=400, detail="Topic is required.")

    cfg = get_effective_settings(req.api_key or "")
    clips = plan_clip_durations(req.target_duration_seconds, int(cfg["max_clip_seconds"]))
    channel_name = (
        req.custom_channel_name
        if req.channel_id == "custom" and req.custom_channel_name
        else resolve_channel(req.channel_id).name
    )
    job_id = f"short_{uuid.uuid4().hex[:10]}"
    job = db.create_job(
        {
            "id": job_id,
            "topic": req.topic.strip(),
            "channel_id": req.channel_id,
            "channel_name": channel_name,
            "target_duration": req.target_duration_seconds,
            "clip_count": len(clips),
            "aesthetic_id": req.aesthetic_id,
            "hook_id": req.hook_id,
            "transition_id": req.transition_id,
        }
    )
    pos = enqueue_job(job_id, run_generation_pipeline, job_id, req)
    return db.get_job(job_id) or job


@app.post("/api/upload-and-analyze")
async def upload_and_analyze(
    background_tasks: BackgroundTasks,
    clips: List[UploadFile] = File(...),
    channel_id: str = Form("devotional_myth"),
    custom_channel_name: str = Form(""),
    custom_niche: str = Form(""),
    custom_tone: str = Form(""),
    user_hint: str = Form(""),
    aesthetic_id: str = Form("hyper_real"),
    transition_id: str = Form("fade"),
    music_volume: float = Form(0.25),
    auto_publish: bool = Form(False),
    privacy_status: str = Form("public"),
    contains_synthetic_media: str = Form("yes"),
    music: Optional[UploadFile] = File(None),
    thumbnail: Optional[UploadFile] = File(None),
):
    """Upload 1 or more clips created in Gemini/Flow web app (Jio AI Pro subscription).
    Stitches them seamlessly, watches the video with `gemini-4-hydrogen` (Free Tier),
    generates viral SEO + music recommendations + 9:16 thumbnail, and auto-deletes
    all local media after live YouTube upload.
    """
    if not clips:
        raise HTTPException(status_code=400, detail="Please upload at least one video clip.")

    job_id = f"short_{uuid.uuid4().hex[:10]}"
    saved_clips: List[str] = []
    for idx, f in enumerate(clips, start=1):
        ext = (f.filename or ".mp4").rsplit(".", 1)[-1].lower()
        if ext not in ("mp4", "mov", "webm", "mkv"):
            ext = "mp4"
        dest = CLIPS_DIR / f"{job_id}_up{idx:02d}.{ext}"
        dest.write_bytes(await f.read())
        saved_clips.append(str(dest))

    music_path = ""
    if music and music.filename:
        mext = music.filename.rsplit(".", 1)[-1].lower()
        mdest = AUDIO_DIR / f"{job_id}_music.{mext}"
        mdest.write_bytes(await music.read())
        music_path = str(mdest)

    thumb_path = ""
    if thumbnail and thumbnail.filename:
        text_ext = thumbnail.filename.rsplit(".", 1)[-1].lower()
        tdest = THUMBNAILS_DIR / f"{job_id}_custom.{text_ext}"
        tdest.write_bytes(await thumbnail.read())
        thumb_path = str(tdest)

    channel_name = (
        custom_channel_name
        if channel_id == "custom" and custom_channel_name
        else resolve_channel(channel_id).name
    )
    job = db.create_job(
        {
            "id": job_id,
            "topic": user_hint.strip() or f"Uploaded Short ({len(saved_clips)} clip{'s' if len(saved_clips) > 1 else ''})",
            "channel_id": channel_id,
            "channel_name": channel_name,
            "target_duration": len(saved_clips) * 10,
            "clip_count": len(saved_clips),
            "aesthetic_id": aesthetic_id,
            "hook_id": "curiosity_gap",
            "transition_id": transition_id,
        }
    )
    is_ai_content = str(contains_synthetic_media).strip().lower() in ("yes", "true", "1")
    enqueue_job(
        job_id,
        run_upload_pipeline,
        job_id,
        saved_clips,
        channel_id,
        custom_channel_name,
        custom_niche,
        custom_tone,
        user_hint,
        aesthetic_id,
        transition_id,
        music_path,
        music_volume,
        thumb_path,
        auto_publish,
        privacy_status,
        is_ai_content,
    )
    return db.get_job(job_id) or job


@app.get("/api/jobs")
def get_jobs() -> List[Dict[str, Any]]:
    return db.list_jobs()


@app.get("/api/jobs/{job_id}")
def get_single_job(job_id: str) -> Dict[str, Any]:
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.delete("/api/jobs/{job_id}")
def remove_job(job_id: str):
    cancel_local_publish(job_id)
    if not db.delete_job(job_id):
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"deleted": True}


@app.patch("/api/jobs/{job_id}/metadata")
def update_job_metadata(job_id: str, req: UpdateMetadataRequest):
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    meta = job.get("metadata") or {}
    if req.title is not None:
        meta["title"] = req.title
    if req.description is not None:
        meta["description"] = req.description
    if req.tags is not None:
        meta["tags"] = [t.strip() for t in req.tags if t.strip()]
    if req.hashtags is not None:
        meta["hashtags"] = [
            (h if h.startswith("#") else f"#{h}").lower().replace(" ", "")
            for h in req.hashtags if h.strip()
        ]
    if req.pinned_comment is not None:
        meta["pinned_comment"] = req.pinned_comment
    return db.update_job(job_id, metadata_json=meta)


@app.post("/api/jobs/{job_id}/publish")
def publish_or_schedule(job_id: str, req: PublishRequest):
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.get("status") != "completed" or not job.get("video_path"):
        raise HTTPException(status_code=400, detail="Video is not ready to publish yet.")

    meta = job.get("metadata") or {}
    if req.title is not None:
        meta["title"] = req.title
    if req.description is not None:
        meta["description"] = req.description
    if req.tags is not None:
        meta["tags"] = req.tags
    if req.hashtags is not None:
        meta["hashtags"] = [(h if h.startswith("#") else f"#{h}").lower() for h in req.hashtags]
    if req.pinned_comment is not None:
        meta["pinned_comment"] = req.pinned_comment
    db.update_job(job_id, metadata_json=meta, privacy_status=req.privacy_status)

    channel = resolve_channel(job["channel_id"])
    publisher = YouTubePublisher(channel_id=job["channel_id"])
    # Fallback to global token only if this channel doesn't have its own yet
    if not publisher.is_connected() and YouTubePublisher().is_connected():
        publisher = YouTubePublisher()

    if req.mode == "schedule":
        if not req.scheduled_at:
            raise HTTPException(status_code=400, detail="Please choose a date & time to schedule.")

        if req.use_native_youtube_schedule and publisher.is_connected():
            res = publisher.publish_short(
                video_path=job["video_path"],
                title=meta.get("title", job["topic"]),
                description=meta.get("description", ""),
                tags=meta.get("tags", []),
                hashtags=meta.get("hashtags", ["#shorts"]),
                category_id=channel.youtube_category_id,
                privacy_status="private",
                publish_at_iso=req.scheduled_at,
                thumbnail_path=job.get("thumbnail_path"),
                contains_synthetic_media=req.contains_synthetic_media,
            )
            cleaned_note = ""
            if not res["simulated"]:
                removed = cleanup_job_media(job)
                cleaned_note = f" (Auto-deleted {removed} local file(s) after upload.)"
            return db.update_job(
                job_id,
                publish_status="scheduled_youtube",
                scheduled_at=req.scheduled_at,
                timezone=req.timezone,
                video_path=None if not res["simulated"] else job.get("video_path"),
                video_url=None if not res["simulated"] else job.get("video_url"),
                thumbnail_path=None if not res["simulated"] else job.get("thumbnail_path"),
                youtube_video_id=res.get("video_id"),
                youtube_url=res.get("youtube_url"),
                message=res["message"] + cleaned_note,
            )

        # Persistent local scheduler
        schedule_local_publish(job_id, req.scheduled_at)
        return db.update_job(
            job_id,
            publish_status="scheduled",
            scheduled_at=req.scheduled_at,
            timezone=req.timezone,
            message=f"Scheduled locally for {req.scheduled_at} ({req.timezone}).",
        )

    # Publish immediately
    res = publisher.publish_short(
        video_path=job["video_path"],
        title=meta.get("title", job["topic"]),
        description=meta.get("description", ""),
        tags=meta.get("tags", []),
        hashtags=meta.get("hashtags", ["#shorts"]),
        category_id=channel.youtube_category_id,
        privacy_status=req.privacy_status,
        thumbnail_path=job.get("thumbnail_path"),
        pinned_comment=meta.get("pinned_comment") if req.post_pinned_comment else None,
        contains_synthetic_media=req.contains_synthetic_media,
    )
    cleaned_note = ""
    if not res["simulated"]:
        removed = cleanup_job_media(job)
        cleaned_note = f" (Auto-deleted {removed} local file(s) after upload.)"
    return db.update_job(
        job_id,
        publish_status="published" if not res["simulated"] else "published_sim",
        video_path=None if not res["simulated"] else job.get("video_path"),
        video_url=None if not res["simulated"] else job.get("video_url"),
        thumbnail_path=None if not res["simulated"] else job.get("thumbnail_path"),
        youtube_video_id=res.get("video_id"),
        youtube_url=res.get("youtube_url"),
        scheduled_at=None,
        message=res["message"] + cleaned_note,
    )


@app.post("/api/jobs/{job_id}/cancel-schedule")
def cancel_schedule(job_id: str):
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    cancel_local_publish(job_id)
    return db.update_job(
        job_id,
        publish_status="draft",
        scheduled_at=None,
        message="Schedule cancelled. Returned to draft.",
    )


@app.get("/api/tasks")
def list_tasks():
    """Return active AI task notifications (queued, running, needs_action, failed)."""
    return {"tasks": db.list_active_ai_tasks(), "queue": get_queue_status()}


@app.get("/api/tasks/{task_id}")
def get_single_task(task_id: str):
    """Fetch a single task's status/result (used only while user actively waits on the page)."""
    task = db.get_ai_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found.")
    return task


@app.delete("/api/tasks")
def clear_all_tasks():
    """Stop active task, drain waiting queue, delete all notifications, and free memory."""
    return clear_queue()


@app.delete("/api/tasks/{task_id}")
def dismiss_task(task_id: str):
    """Stop (if running/queued) and delete a notification task."""
    cancel_item(task_id)
    return {"deleted": True}


@app.post("/api/youtube/unlisted/analyze-async")
async def analyze_unlisted_short_async(
    video_id: str = Form(...),
    channel_id: str = Form("devotional_myth"),
    current_title: str = Form(""),
    current_description: str = Form(""),
    user_hint: str = Form(""),
    video_file: Optional[UploadFile] = File(None),
):
    """Queue Unlisted Short AI SEO analysis in the background FIFO queue (returns immediately)."""
    existing = db.find_active_task_for_video(video_id, "unlisted_analyze")
    if existing:
        raise HTTPException(
            status_code=409,
            detail="This video is already queued or running in Task Queue. Please wait for it to finish.",
        )
    ch = resolve_channel(channel_id)
    task_id = f"task_{uuid.uuid4().hex[:10]}"
    temp_path = ""
    if video_file and video_file.filename:
        ext = video_file.filename.rsplit(".", 1)[-1].lower()
        if ext not in ("mp4", "mov", "webm", "mkv"):
            ext = "mp4"
        dest = CLIPS_DIR / f"tmp_unlisted_{task_id}.{ext}"
        dest.write_bytes(await video_file.read())
        temp_path = str(dest)

    task = db.create_ai_task(
        {
            "id": task_id,
            "task_type": "unlisted_analyze",
            "channel_id": channel_id,
            "channel_name": ch.name,
            "target_video_id": video_id,
            "title": current_title or user_hint or f"Unlisted Short {video_id}",
            "message": "Queued — running AI SEO in background...",
        }
    )

    def _run_unlisted():
        from .services.video_analyzer_seo import VideoAnalyzerSeoAgent
        from .services.gemini_client import generate_json

        try:
            cfg = get_effective_settings()
            api_key = cfg["api_key"] or None
            text_model = cfg["text_model"]
            if temp_path and Path(temp_path).exists():
                analyzer = VideoAnalyzerSeoAgent(api_key=api_key, model_name=text_model)
                research, metadata, extras = analyzer.analyze_video(
                    video_path=temp_path,
                    channel=ch,
                    user_hint=user_hint or current_title,
                    duration_seconds=30,
                )
                result = {
                    "video_id": video_id,
                    "channel_id": channel_id,
                    "analysis_mode": "video_frames",
                    "warning": analyzer.last_error,
                    "research": research.model_dump(),
                    "metadata": apply_channel_seo_defaults(metadata.model_dump(), ch),
                    "visual_analysis": extras.get("visual_analysis", {}),
                }
            else:
                has_meta = bool(ch.meta_access_token and (ch.ig_account_id or ch.fb_page_id))
                meta_extra = (
                    "Also generate `instagram_caption` and `facebook_caption` inside `metadata`.\n"
                    if has_meta else ""
                )
                prompt = (
                    "You are an elite YouTube Shorts Growth Strategist & SEO Expert. Write at the SAME high quality as the Gemini app.\n"
                    f"{build_channel_instructions(ch)}\n"
                    f"Existing title: {current_title}\n"
                    f"Existing description: {current_description[:350]}\n"
                    f"Creator note: {user_hint}\n{meta_extra}"
                    "NEVER copy the raw topic as the title or squash sentences into giant hashtags.\n"
                    "Return ONLY valid JSON:\n"
                    '{"research":{"niche_analysis":"1 crisp sentence","viral_probability_score":94,'
                    '"recommended_posting_windows":["06:30","12:00","19:00"]},'
                    '"metadata":{"title":"38-58 char hook + 1-2 emojis","description":"hook + story + CTA + lowercase hashtags",'
                    '"tags":["15-20 real searchable tags"],"hashtags":["#shorts","#viral","#trending"],'
                    '"pinned_comment":"reply trigger","instagram_caption":"...","facebook_caption":"..."}}'
                )
                data = generate_json(model=text_model, prompt=prompt, api_key=api_key, temperature=0.8, max_output_tokens=2048)
                meta = apply_channel_seo_defaults(data.get("metadata", {}), ch)
                meta["title"] = str(meta.get("title", "")).strip()[:100]
                result = {
                    "video_id": video_id,
                    "channel_id": channel_id,
                    "analysis_mode": "gemini_seo",
                    "warning": None,
                    "research": data.get("research", {}),
                    "metadata": meta,
                }
            if is_cancelled(task_id):
                db.delete_ai_task(task_id)
                return
            db.update_ai_task(
                task_id,
                status="needs_action",
                message="Completed — click to review & update on YouTube.",
                result_json=result,
            )
        except Exception as e:
            db.update_ai_task(task_id, status="failed", error=str(e), message=f"Failed: {str(e)[:180]}")
        finally:
            if temp_path and Path(temp_path).exists():
                try:
                    Path(temp_path).unlink()
                except Exception:
                    pass

    enqueue_ai_task(task_id, _run_unlisted)
    return db.get_ai_task(task_id) or task


@app.post("/api/youtube/public/analyze-async")
def analyze_public_short_async(
    video_id: str = Form(...),
    channel_id: str = Form("devotional_myth"),
    current_title: str = Form(""),
    current_description: str = Form(""),
    current_tags: str = Form(""),
    views: int = Form(0),
    likes: int = Form(0),
    comments: int = Form(0),
    user_hint: str = Form(""),
):
    """Queue Public Short audit & Viral Score comparison in the background FIFO queue."""
    existing = db.find_active_task_for_video(video_id, "public_analyze")
    if existing:
        raise HTTPException(
            status_code=409,
            detail="This video is already queued or running in Task Queue. Please wait for it to finish.",
        )
    ch = resolve_channel(channel_id)
    task_id = f"task_{uuid.uuid4().hex[:10]}"
    task = db.create_ai_task(
        {
            "id": task_id,
            "task_type": "public_analyze",
            "channel_id": channel_id,
            "channel_name": ch.name,
            "target_video_id": video_id,
            "title": current_title or user_hint or f"Public Short {video_id}",
            "message": "Queued — auditing live Short in background...",
        }
    )

    def _run_public():
        try:
            res = analyze_public_short(
                video_id=video_id,
                channel_id=channel_id,
                current_title=current_title,
                current_description=current_description,
                current_tags=current_tags,
                views=views,
                likes=likes,
                comments=comments,
                user_hint=user_hint,
            )
            res["channel_id"] = channel_id
            prev_s = res.get("prev_viral_score", 0)
            new_s = res.get("new_viral_score", 0)
            if is_cancelled(task_id):
                db.delete_ai_task(task_id)
                return
            warn_note = f" (Fallback: {res['warning'][:90]})" if res.get("warning") else ""
            db.update_ai_task(
                task_id,
                status="needs_action",
                message=f"Ready ({prev_s}% → {new_s}%) — click to apply upgrade.{warn_note}",
                result_json=res,
            )
        except Exception as e:
            db.update_ai_task(task_id, status="failed", error=str(e), message=f"Failed: {str(e)[:180]}")

    enqueue_ai_task(task_id, _run_public)
    return db.get_ai_task(task_id) or task


@app.get("/api/schedule")
def get_schedule():
    return db.list_scheduled_jobs()


@app.get("/api/settings")
def get_settings():
    cfg = get_effective_settings()
    return {
        "gemini_configured": bool(cfg["api_key"]),
        "veo_model_id": cfg["veo_model"],
        "gemini_text_model": cfg["text_model"],
        "imagen_model_id": cfg["imagen_model"],
        "max_clip_seconds": int(cfg["max_clip_seconds"]),
        "ffmpeg_available": has_ffmpeg(),
        "youtube": YouTubePublisher().get_status(),
    }


@app.post("/api/settings")
def save_settings(req: SettingsUpdateRequest):
    if req.gemini_api_key is not None:
        db.set_setting("gemini_api_key", req.gemini_api_key.strip())
    if req.veo_model_id is not None:
        db.set_setting("veo_model_id", req.veo_model_id.strip())
    if req.gemini_text_model is not None:
        db.set_setting("gemini_text_model", req.gemini_text_model.strip())
    if req.imagen_model_id is not None:
        db.set_setting("imagen_model_id", req.imagen_model_id.strip())
    if req.max_clip_seconds is not None:
        db.set_setting("max_clip_seconds", str(max(5, min(15, req.max_clip_seconds))))
    return get_settings()


@app.post("/api/youtube/client-secret")
async def upload_client_secret(
    file: UploadFile = File(...),
    channel_id: str = Form(""),
):
    content = await file.read()
    yt = YouTubePublisher(channel_id=channel_id.strip() or None)
    yt.secret_path.parent.mkdir(parents=True, exist_ok=True)
    yt.secret_path.write_bytes(content)
    return {
        "uploaded": True,
        "channel_id": channel_id.strip() or None,
        "youtube": yt.get_status(),
        "channels": _channels_with_yt_status(),
    }


@app.get("/api/youtube/auth-url")
def youtube_auth_url(channel_id: str = Query(default="")):
    try:
        return {"auth_url": YouTubePublisher(channel_id=channel_id.strip() or None).get_auth_url()}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/youtube/callback")
def youtube_callback(code: str, state: str = ""):
    try:
        YouTubePublisher().exchange_code(code, state=state or None)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"OAuth failed: {e}")
    return RedirectResponse(url="/?youtube=connected")


@app.post("/api/youtube/disconnect")
def youtube_disconnect(channel_id: str = Query(default="")):
    YouTubePublisher(channel_id=channel_id.strip() or None).disconnect()
    return {"connected": False, "channels": _channels_with_yt_status()}


@app.get("/api/channels")
def api_list_channels():
    return {"channels": _channels_with_yt_status()}


@app.post("/api/channels")
def api_save_channel(
    id: str = Form(""),
    name: str = Form(...),
    niche: str = Form(""),
    target_audience: str = Form(""),
    tone: str = Form(""),
    keywords: str = Form(""),
    default_hashtags: str = Form(""),
    default_description: str = Form(""),
    best_posting_hours: str = Form("06:30, 12:00, 19:00"),
    youtube_category_id: str = Form("19"),
    primary_color: str = Form("#f59e0b"),
    ig_account_id: str = Form(""),
    fb_page_id: str = Form(""),
    meta_access_token: str = Form(""),
):
    """Create or update a channel profile with default keywords, lowercase hashtags,
    and description template used across all generation & optimization tabs.
    """
    clean_name = name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Channel name is required.")
    cid = id.strip().lower().replace(" ", "_")
    if not cid:
        slug = "".join(c for c in clean_name.lower() if c.isalnum() or c == "_")[:24]
        cid = f"ch_{slug or uuid.uuid4().hex[:6]}"

    kw_list = list(dict.fromkeys([k.strip().lower() for k in keywords.split(",") if k.strip()]))
    ht_list = []
    for h in default_hashtags.replace(",", " ").split():
        s = h.strip().lower().replace(" ", "")
        if not s:
            continue
        if not s.startswith("#"):
            s = f"#{s}"
        if s not in ht_list:
            ht_list.append(s)
    hours_list = [h.strip() for h in best_posting_hours.split(",") if h.strip()] or ["06:30", "12:00", "19:00"]

    existing = db.get_db_channel(cid) or {}
    saved_token = meta_access_token.strip() or existing.get("meta_access_token", "")
    saved = db.upsert_db_channel(
        {
            "id": cid,
            "name": clean_name,
            "niche": niche.strip(),
            "target_audience": target_audience.strip() or "Viewers interested in " + (niche.strip() or clean_name),
            "tone": tone.strip() or "Engaging, epic, authentic",
            "keywords": kw_list,
            "default_hashtags": ht_list,
            "default_description": default_description.strip(),
            "best_posting_hours": hours_list,
            "youtube_category_id": youtube_category_id.strip() or "19",
            "primary_color": primary_color.strip() or "#f59e0b",
            "ig_account_id": ig_account_id.strip(),
            "fb_page_id": fb_page_id.strip(),
            "meta_access_token": saved_token,
        }
    )
    saved.pop("meta_access_token", None)
    return {"channel": saved, "channels": _channels_with_yt_status()}


@app.delete("/api/channels/{channel_id}")
def api_delete_channel(channel_id: str):
    db.delete_db_channel(channel_id)
    return {"deleted": True, "channels": _channels_with_yt_status()}


@app.get("/api/youtube/public")
def list_public_youtube_videos(channel_id: str = Query(default="")):
    """Fetch recent Public videos with views/likes/comments from the selected channel."""
    yt = YouTubePublisher(channel_id=channel_id.strip() or None)
    if not yt.is_connected():
        yt = YouTubePublisher()
    if not yt.is_connected():
        raise HTTPException(status_code=400, detail="Connect a YouTube channel in Channels/Settings first.")
    try:
        return {
            "videos": yt.list_my_videos(
                max_results=30, privacy_filter=("public",), include_stats=True
            )
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not fetch public videos: {e}")


@app.post("/api/youtube/public/analyze")
def analyze_public_short(
    video_id: str = Form(...),
    channel_id: str = Form("devotional_myth"),
    current_title: str = Form(""),
    current_description: str = Form(""),
    current_tags: str = Form(""),
    views: int = Form(0),
    likes: int = Form(0),
    comments: int = Form(0),
    user_hint: str = Form(""),
):
    """Audit an existing Public Short's SEO, score PREVIOUS vs NEW viral potential,
    and generate upgraded metadata to boost reach.
    """
    from .services.gemini_client import analyze_youtube_url_json, generate_json

    cfg = get_effective_settings()
    api_key = cfg["api_key"] or None
    text_model = cfg["text_model"]
    channel = resolve_channel(channel_id)

    # Compute an objective baseline score from current metadata completeness too
    t_len = len(current_title.strip())
    d_len = len(current_description.strip())
    tag_count = len([t for t in current_tags.split(",") if t.strip()])
    has_shorts_tag = "#shorts" in current_description.lower() or "#shorts" in current_title.lower()
    baseline = 38
    if 25 <= t_len <= 60:
        baseline += 14
    elif t_len > 10:
        baseline += 7
    if d_len >= 80:
        baseline += 12
    elif d_len >= 20:
        baseline += 6
    if tag_count >= 10:
        baseline += 12
    elif tag_count >= 3:
        baseline += 6
    if has_shorts_tag:
        baseline += 8
    baseline = min(baseline, 82)

    niche_extra = ""
    if "devotion" in channel.niche.lower() or "spirit" in channel.niche.lower() or "god" in channel.niche.lower():
        niche_extra = (
            "Include natural English + Hindi/devotional search terms when relevant "
            "(e.g. mahadev, har har mahadev, sanatan dharma, darshan, sacred temple, mythology), "
            "and write a heartfelt chant/question pinned_comment that drives instant replies.\n"
        )

    warning = None
    analysis_mode = "heuristic"
    if api_key and len(api_key) > 10:
        try:
            prompt = (
                "You are an elite YouTube Shorts Growth Strategist & SEO Expert. Write at the SAME high quality as the Gemini app.\n"
                f"Audit this EXISTING PUBLIC YouTube Short and craft genuinely VIRAL, high-CTR, search-optimized metadata.\n"
                f"{build_channel_instructions(channel)}\n"
                f"Current Stats: {views} views, {likes} likes, {comments} comments\n"
                f"Current Title: {current_title}\n"
                f"Current Description: {current_description[:400]}\n"
                f"Current Tags ({tag_count}): {current_tags[:300]}\n"
                f"Creator note: {user_hint}\n"
                f"{niche_extra}"
                "STRICT QUALITY RULES:\n"
                "- NEVER copy the creator's topic sentence verbatim as the title.\n"
                "- title: Creative, scroll-stopping, emotional/curiosity hook (38-58 chars) with 1-2 relevant emojis.\n"
                "- description: Line 1 = strong hook (visible before 'more'). Lines 2-3 = engaging story/meaning with naturally woven keywords. Line 4 = save/share/subscribe CTA. End with clean lowercase hashtags.\n"
                "- tags: 15-20 REAL, high-volume searchable YouTube tags (mix of short-tail, mid-tail & long-tail phrases people actually type on YouTube). Do NOT combine a whole sentence into one tag.\n"
                "- hashtags: 6-10 REAL, natural, STRICTLY LOWERCASE hashtags (include #shorts, #viral, #trending + short searchable niche/topic tags). NEVER smash multiple words from the prompt into a giant hashtag.\n"
                "- pinned_comment: Short, irresistible question or chant triggering immediate comments.\n"
                "- Score honestly: `prev_viral_score` (25-82) and `new_viral_score` (85-98).\n"
                "Return ONLY valid JSON matching:\n"
                '{"prev_viral_score":52,"new_viral_score":94,'
                '"prev_issues":["specific issue 1","specific issue 2","specific issue 3"],'
                '"improvements":["specific upgrade 1","specific upgrade 2","specific upgrade 3"],'
                '"metadata":{"title":"...","description":"...","tags":["..."],'
                '"hashtags":["#shorts","#viral","#trending"],"pinned_comment":"..."}}'
            )

            # 1. Watch the LIVE Public YouTube video directly via URL (zero local upload!)
            data = None
            yt_url = f"https://www.youtube.com/watch?v={video_id}"
            try:
                data = analyze_youtube_url_json(
                    model=text_model,
                    youtube_url=yt_url,
                    prompt=prompt,
                    api_key=api_key,
                    temperature=0.8,
                    max_output_tokens=2048,
                )
                analysis_mode = "youtube_url"
            except Exception as url_err:
                logger.info(f"Direct YouTube URL watch unavailable ({url_err}); running fast Gemini SEO.")
                data = generate_json(
                    model=text_model,
                    prompt=prompt,
                    api_key=api_key,
                    temperature=0.8,
                    max_output_tokens=2048,
                )
                analysis_mode = "gemini_seo"

            prev_score = int(data.get("prev_viral_score") or baseline)
            new_score = int(data.get("new_viral_score") or max(prev_score + 20, 92))
            prev_score = max(15, min(prev_score, 88))
            new_score = max(prev_score + 1, min(new_score, 99))

            meta = apply_channel_seo_defaults(data.get("metadata", {}), channel)
            meta["title"] = str(meta.get("title", "")).strip()[:100]

            return {
                "video_id": video_id,
                "analysis_mode": analysis_mode,
                "warning": None,
                "prev_viral_score": prev_score,
                "new_viral_score": new_score,
                "score_delta": new_score - prev_score,
                "prev_issues": data.get("prev_issues", [])[:4],
                "improvements": data.get("improvements", [])[:4],
                "metadata": meta,
            }
        except Exception as e:
            warning = str(e)
            logger.warning(f"Public Short Gemini analysis failed: {e}")
    else:
        warning = "No GEMINI_API_KEY configured."

    # Smart keyword-aware fallback (also applies channel defaults & NEVER squashes sentences into 1 hashtag)
    issues = []
    if t_len < 25 or t_len > 60:
        issues.append("Title length is suboptimal for mobile Shorts feed.")
    if d_len < 60:
        issues.append("Description is too thin for search indexing.")
    if tag_count < 8:
        issues.append(f"Only {tag_count} tags used (aim for 15+).")
    if not has_shorts_tag:
        issues.append("Missing #shorts hashtag.")
    if not issues:
        issues.append("Hook & keyword density can be sharpened for higher CTR.")

    context_text = (user_hint or current_title or channel.niche).strip()
    low_ctx = context_text.lower()

    smart_tags = list(channel.keywords or [])
    smart_hashtags = ["#shorts", "#viral", "#trending"] + list(channel.default_hashtags or [])

    # Smart entity/theme extraction for devotional, gods, festivals & travel
    deity_map = {
        "shiv": ("#mahadev", "lord shiva", "har har mahadev"),
        "shiva": ("#mahadev", "lord shiva", "mahadev"),
        "mahadev": ("#mahadev", "mahadev status", "bholenath"),
        "ganesh": ("#ganesha", "lord ganesha", "ganpati bappa"),
        "lakshmi": ("#laxmi", "goddess lakshmi", "mata lakshmi"),
        "laxmi": ("#laxmi", "goddess lakshmi", "maa laxmi"),
        "krishna": ("#krishna", "lord krishna", "radhe krishna"),
        "ram": ("#jaishreeram", "lord rama", "jai shree ram"),
        "hanuman": ("#hanuman", "lord hanuman", "jai bajrangbali"),
        "durga": ("#maadurga", "goddess durga", "maa durga"),
    }
    matched_deity = False
    for key, (ht, t1, t2) in deity_map.items():
        if key in low_ctx:
            matched_deity = True
            smart_hashtags.append(ht)
            smart_tags.extend([t1, t2])
    if matched_deity or any(w in low_ctx for w in ("god", "hindu", "temple", "bhakti", "devotion", "spirit", "sanatan")):
        smart_hashtags.extend(["#bhakti", "#devotional", "#sanatandharma"])
        smart_tags.extend(["bhakti", "devotional shorts", "sanatan dharma", "hindu gods"])
    if "new year" in low_ctx:
        year = "2027" if "2027" in low_ctx else ("2026" if "2026" in low_ctx else "")
        if year:
            smart_hashtags.extend([f"#happynewyear{year}", f"#newyear{year}"])
            smart_tags.extend([f"happy new year {year}", f"new year wishes {year}", f"happy new year {year} status"])
        else:
            smart_hashtags.append("#happynewyear")
            smart_tags.append("happy new year wishes")
    smart_tags.extend([context_text.lower(), "youtube shorts", "viral shorts"])

    fallback_title = (
        f"Divine Blessings for Happy New Year 2027! 🙏✨"
        if "new year" in low_ctx and "2027" in low_ctx and matched_deity
        else (f"Divine Blessings From {channel.name} 🙏✨" if matched_deity else f"{context_text[:52]} ✨")
    )
    fallback_meta = apply_channel_seo_defaults(
        {
            "title": fallback_title[:58],
            "description": (
                f"✨ Experience pure divine blessings — {context_text}.\n\n"
                f"Share this sacred Short with your loved ones and welcome positivity, peace, and prosperity! 🙏"
            ),
            "tags": smart_tags,
            "hashtags": smart_hashtags,
            "pinned_comment": (
                "Comment 'Har Har Mahadev 🙏' to receive divine blessings!"
                if matched_deity
                else "What did you think? Comment below 👇"
            ),
        },
        channel,
    )
    new_score = max(baseline + 22, 91)
    return {
        "video_id": video_id,
        "analysis_mode": "heuristic",
        "warning": warning,
        "prev_viral_score": baseline,
        "new_viral_score": min(new_score, 96),
        "score_delta": min(new_score, 96) - baseline,
        "prev_issues": issues[:4],
        "improvements": [
            "Rewrote title into a crisp mobile-friendly hook with emoji.",
            "Expanded description with searchable keywords, channel footer & CTA.",
            "Added relevant niche/deity/festival tags & strictly lowercase hashtags.",
        ],
        "metadata": fallback_meta,
    }


@app.get("/api/youtube/unlisted")
def list_unlisted_youtube_videos(channel_id: str = Query(default="")):
    """Fetch recent Unlisted / Private / Draft videos from the selected YouTube channel."""
    yt = YouTubePublisher(channel_id=channel_id.strip() or None)
    if not yt.is_connected():
        yt = YouTubePublisher()
    if not yt.is_connected():
        raise HTTPException(status_code=400, detail="Connect a YouTube channel in Channels/Settings first.")
    try:
        return {"videos": yt.list_my_videos(max_results=30, privacy_filter=("unlisted", "private"))}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Could not fetch channel videos: {e}")


@app.post("/api/youtube/unlisted/analyze")
async def analyze_unlisted_short(
    video_id: str = Form(...),
    channel_id: str = Form("devotional_myth"),
    current_title: str = Form(""),
    current_description: str = Form(""),
    user_hint: str = Form(""),
    video_file: Optional[UploadFile] = File(None),
):
    """Generate viral SEO metadata for an already-uploaded Unlisted/Private Short.
    If an optional local MP4 is supplied, `gemini-4-hydrogen` watches the real frames
    and immediately deletes the temporary file afterwards (nothing is stored).
    """
    from .services.gemini_client import analyze_youtube_url_json, generate_json
    from .services.video_analyzer_seo import VideoAnalyzerSeoAgent

    cfg = get_effective_settings()
    api_key = cfg["api_key"] or None
    text_model = cfg["text_model"]
    channel = resolve_channel(channel_id)

    temp_path = None
    try:
        if video_file and video_file.filename:
            ext = video_file.filename.rsplit(".", 1)[-1].lower()
            if ext not in ("mp4", "mov", "webm", "mkv"):
                ext = "mp4"
            temp_path = CLIPS_DIR / f"tmp_unlisted_{uuid.uuid4().hex[:8]}.{ext}"
            temp_path.write_bytes(await video_file.read())

            analyzer = VideoAnalyzerSeoAgent(api_key=api_key, model_name=text_model)
            research, metadata, extras = analyzer.analyze_video(
                video_path=str(temp_path),
                channel=channel,
                user_hint=user_hint or current_title,
                duration_seconds=30,
            )
            return {
                "video_id": video_id,
                "analyzed_frames": True,
                "warning": analyzer.last_error,
                "research": research.model_dump(),
                "metadata": metadata.model_dump(),
                "visual_analysis": extras.get("visual_analysis", {}),
            }

        # Fast, high-CTR viral SEO generation tuned for YouTube Shorts algorithm
        context_text = (user_hint or current_title or current_description or channel.niche).strip()
        meta_extra = ""
        has_ig = bool(channel.meta_access_token and channel.ig_account_id)
        has_fb = bool(channel.meta_access_token and channel.fb_page_id)
        if has_ig or has_fb:
            meta_extra = (
                "Also generate `instagram_caption` (punchy hook + emojis + 8-12 lowercase IG hashtags) "
                "and `facebook_caption` (shareable hook + short story + lowercase hashtags) inside `metadata`.\n"
            )
        niche_extra = ""
        if channel.id == "devotional_myth":
            niche_extra = (
                "Include relevant English + popular devotional/Hindi search terms when fitting "
                "(e.g. mahadev, har har mahadev, sanatan, darshan, sacred temple, mythology), "
                "and make the pinned_comment a heartfelt chant/question that inspires instant replies.\n"
            )
        if api_key and len(api_key) > 10:
            try:
                prompt = (
                    "You are an elite YouTube Shorts Growth Strategist & SEO Expert. Write at the SAME high quality as the Gemini app.\n"
                    f"Channel: {channel.name} | Niche: {channel.niche} | Audience: {channel.target_audience} | Tone: {channel.tone}\n"
                    f"Channel Keywords: {', '.join(channel.keywords)}\n"
                    f"Channel Default Lowercase Hashtags: {' '.join(channel.default_hashtags)}\n"
                    f"Channel Description Footer: {channel.default_description[:200]}\n"
                    f"Existing title: {current_title}\n"
                    f"Existing description: {current_description[:350]}\n"
                    f"Creator note: {user_hint}\n"
                    f"{meta_extra}"
                    f"{niche_extra}"
                    "STRICT QUALITY RULES:\n"
                    "- NEVER copy the creator's topic sentence verbatim as the title.\n"
                    "- title: Creative, scroll-stopping, emotional/curiosity hook (38-58 chars) with 1-2 relevant emojis.\n"
                    "- description: Line 1 = strong hook (visible before 'more'). Lines 2-3 = engaging story/meaning with naturally woven search keywords. Line 4 = save/share/subscribe CTA. End with clean lowercase hashtags.\n"
                    "- tags: 15-20 REAL, high-volume searchable YouTube tags (short-tail, mid-tail & long-tail phrases). Do NOT combine a whole sentence into one tag.\n"
                    "- hashtags: 6-10 REAL, natural, STRICTLY LOWERCASE hashtags (include #shorts, #viral, #trending + short searchable niche/topic tags). NEVER smash multiple words from the prompt into a giant hashtag.\n"
                    "- pinned_comment: Short, irresistible question or chant driving immediate comments.\n"
                    "Return ONLY valid JSON:\n"
                    '{"research":{"niche_analysis":"1 crisp sentence","viral_hook_type":"short trigger",'
                    '"retention_psychology":"1 crisp tip","viral_probability_score":94,'
                    '"recommended_posting_windows":["06:30","12:00","19:00"]},'
                    '"metadata":{"title":"...","description":"...","tags":["..."],'
                    '"hashtags":["#shorts","#viral","#trending"],"pinned_comment":"...",'
                    '"instagram_caption":"...","facebook_caption":"..."}}'
                )
                # Skip slow doomed URL fetch for unlisted/private Shorts (Google can't access them);
                # go straight to fast Gemini SEO with thinking_budget=0 (~1-2s).
                data = generate_json(
                    model=text_model,
                    prompt=prompt,
                    api_key=api_key,
                    temperature=0.8,
                    max_output_tokens=2048,
                )
                analysis_mode = "gemini_seo"

                meta = apply_channel_seo_defaults(data.get("metadata", {}), channel)
                meta["title"] = str(meta.get("title", "")).strip()[:100]
                return {
                    "video_id": video_id,
                    "analyzed_frames": analysis_mode == "youtube_url",
                    "analysis_mode": analysis_mode,
                    "warning": None,
                    "research": data.get("research", {}),
                    "metadata": meta,
                }
            except Exception as e:
                warning = str(e)
        else:
            warning = "No GEMINI_API_KEY configured."

        # Heuristic fallback
        words = [w for w in context_text.title().split() if len(w) > 2]
        slug = "".join(c for c in context_text.lower() if c.isalnum())[:16] or "viral"
        hashtags = list(dict.fromkeys(["#shorts", "#viral", f"#{slug}", "#trending", "#fyp", "#explore"]))
        return {
            "video_id": video_id,
            "analyzed_frames": False,
            "warning": warning,
            "research": {
                "niche_analysis": f"Optimized for {channel.niche}.",
                "viral_probability_score": 91,
                "recommended_posting_windows": channel.best_posting_hours,
            },
            "metadata": {
                "title": f"{' '.join(words[:5])} 🤯"[:60] if words else "Watch Till The End 🤯",
                "description": f"{context_text}\n\n🔔 Subscribe to {channel.name}!\n\n{' '.join(hashtags)}",
                "tags": list(dict.fromkeys([context_text.lower(), "youtube shorts", "viral shorts", *channel.keywords])),
                "hashtags": hashtags,
                "pinned_comment": "Which part hit the hardest? Comment below 👇",
            },
        }
    finally:
        # Always delete temporary uploaded file immediately and reclaim memory
        if temp_path and temp_path.exists():
            try:
                temp_path.unlink()
            except Exception:
                pass
        from .services.scheduler import run_memory_gc
        run_memory_gc(max_temp_age_seconds=3600)


@app.post("/api/youtube/unlisted/{video_id}/update")
async def update_unlisted_youtube_video(
    video_id: str,
    channel_id: str = Form(""),
    title: str = Form(...),
    description: str = Form(""),
    tags: str = Form(""),
    hashtags: str = Form(""),
    category_id: str = Form("22"),
    privacy_status: str = Form("public"),
    scheduled_at: str = Form(""),
    pinned_comment: str = Form(""),
    post_pinned_comment: bool = Form(False),
    contains_synthetic_media: str = Form("yes"),
    crosspost_facebook: bool = Form(False),
    crosspost_instagram: bool = Form(False),
    fb_video_id: str = Form(""),
    instagram_caption: str = Form(""),
    facebook_caption: str = Form(""),
    public_video_url: str = Form(""),
    thumbnail: Optional[UploadFile] = File(None),
):
    """Apply viral SEO metadata, optional thumbnail, and publish/schedule an existing
    Unlisted/Private YouTube Short WITHOUT losing its attached YouTube sound.
    Optionally also updates Facebook / posts Instagram Reel in the same 1 click.
    """
    from .services.meta_publisher import MetaPublisher

    yt = YouTubePublisher(channel_id=channel_id.strip() or None)
    if not yt.is_connected():
        yt = YouTubePublisher()
    temp_thumb = None
    try:
        if thumbnail and thumbnail.filename:
            ext = thumbnail.filename.rsplit(".", 1)[-1].lower()
            temp_thumb = THUMBNAILS_DIR / f"tmp_ut_{uuid.uuid4().hex[:8]}.{ext}"
            temp_thumb.write_bytes(await thumbnail.read())

        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        hash_list = [
            (h if h.startswith("#") else f"#{h}").lower().replace(" ", "")
            for h in hashtags.replace(",", " ").split()
            if h.strip()
        ]
        is_ai_content = str(contains_synthetic_media).strip().lower() in ("yes", "true", "1")
        res = yt.update_existing_short(
            video_id=video_id,
            title=title,
            description=description,
            tags=tag_list,
            hashtags=hash_list,
            category_id=category_id,
            privacy_status=privacy_status,
            publish_at_iso=scheduled_at.strip() or None,
            thumbnail_path=str(temp_thumb) if temp_thumb else None,
            pinned_comment=pinned_comment.strip() if post_pinned_comment else None,
            contains_synthetic_media=is_ai_content,
        )

        # Optional 1-click Meta cross-post / draft update
        ch = resolve_channel(channel_id)
        meta_pub = MetaPublisher(
            access_token=ch.meta_access_token,
            ig_account_id=ch.ig_account_id,
            fb_page_id=ch.fb_page_id,
        )
        social_results = []
        if crosspost_facebook and meta_pub.fb_configured:
            if fb_video_id.strip():
                social_results.append(
                    meta_pub.update_facebook_video(
                        fb_video_id=fb_video_id.strip(),
                        title=title,
                        description=facebook_caption.strip() or description,
                        published=(privacy_status == "public"),
                    )
                )
            elif public_video_url.strip():
                social_results.append(
                    meta_pub.publish_facebook_video(
                        title=title,
                        description=facebook_caption.strip() or description,
                        video_url=public_video_url.strip(),
                        published=(privacy_status == "public"),
                    )
                )
        if crosspost_instagram and meta_pub.ig_configured:
            if public_video_url.strip():
                social_results.append(
                    meta_pub.publish_instagram_reel(
                        video_url=public_video_url.strip(),
                        caption=instagram_caption.strip() or description,
                    )
                )
            else:
                social_results.append(
                    {"ok": False, "platform": "instagram", "error": "Paste a public HTTPS video URL for IG Reels auto-post (or copy the generated IG caption)."}
                )
        if social_results:
            res["social_results"] = social_results
            parts = [
                f"{sr['platform'].title()}: {'OK' if sr.get('ok') else sr.get('error', 'Failed')}"
                for sr in social_results
            ]
            res["message"] = f"{res['message']} | {' | '.join(parts)}"
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        if temp_thumb and temp_thumb.exists():
            try:
                temp_thumb.unlink()
            except Exception:
                pass
