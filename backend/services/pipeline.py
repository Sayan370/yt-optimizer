"""End-to-end async multi-clip YouTube Shorts generation pipeline."""
import logging
from pathlib import Path
from typing import Dict
from .. import db
from ..config import (
    CLIPS_DIR,
    GEMINI_API_KEY,
    GEMINI_TEXT_MODEL,
    HOOK_ARCHETYPES,
    IMAGEN_MODEL_ID,
    MAX_CLIP_SECONDS,
    TRANSITION_STYLES,
    VEO_MODEL_ID,
    VISUAL_AESTHETICS,
)
from ..models.channel import CHANNEL_PRESETS, ChannelProfile, apply_channel_seo_defaults, resolve_channel
from ..models.schemas import GenerateRequest
from .market_research_seo import MarketResearchSeoAgent
from .storyboard_agent import StoryboardAgent
from .thumbnail_agent import ThumbnailAgent
from .veo_engine import VeoEngine
from .video_stitcher import extract_last_frame, stitch_clips

logger = logging.getLogger(__name__)


def _resolve_channel(req: GenerateRequest) -> ChannelProfile:
    if req.channel_id != "custom":
        return resolve_channel(req.channel_id)
    return ChannelProfile(
        id="custom",
        name=req.custom_channel_name or "Custom Channel",
        niche=req.custom_niche or "Trending Stories",
        target_audience=req.custom_audience or "Curious viewers (16-40)",
        tone=req.custom_tone or "Engaging, creative, crisp",
        visual_style="Cinematic photorealism",
        camera_preference="Fluid orbital tracking",
        hook_style="Curiosity gap",
        primary_color="#10b981",
        youtube_category_id="22",
        keywords=["shorts", "viral", "trending"],
    )


def _lookup(items, item_id: str) -> Dict:
    for it in items:
        if it["id"] == item_id:
            return it
    return items[0]


def get_effective_settings(override_api_key: str = "") -> Dict[str, str]:
    return {
        "api_key": (override_api_key or db.get_setting("gemini_api_key", "") or GEMINI_API_KEY).strip(),
        "veo_model": db.get_setting("veo_model_id", VEO_MODEL_ID) or VEO_MODEL_ID,
        "text_model": db.get_setting("gemini_text_model", GEMINI_TEXT_MODEL) or GEMINI_TEXT_MODEL,
        "imagen_model": db.get_setting("imagen_model_id", IMAGEN_MODEL_ID) or IMAGEN_MODEL_ID,
        "max_clip_seconds": db.get_setting("max_clip_seconds", str(MAX_CLIP_SECONDS)) or str(MAX_CLIP_SECONDS),
    }


def run_generation_pipeline(job_id: str, req: GenerateRequest) -> None:
    """Synchronous worker executed in a background thread pool."""
    try:
        cfg = get_effective_settings(req.api_key or "")
        api_key = cfg["api_key"] or None
        max_clip = int(cfg["max_clip_seconds"])
        channel = _resolve_channel(req)
        aesthetic = _lookup(VISUAL_AESTHETICS, req.aesthetic_id)
        hook = _lookup(HOOK_ARCHETYPES, req.hook_id)
        transition = _lookup(TRANSITION_STYLES, req.transition_id)

        # Stage 1: Unified Storyboard & Style Bible (multi-clip planner)
        db.update_job(
            job_id,
            stage="storyboard",
            progress=10,
            message=f"Planning unified {req.target_duration_seconds}s storyboard & locked Style Bible...",
        )
        sb_agent = StoryboardAgent(api_key=api_key, model_name=cfg["text_model"])
        storyboard = sb_agent.plan(
            topic=req.topic,
            channel=channel,
            aesthetic_tokens=aesthetic["tokens"],
            hook_style=hook["name"],
            transition_xfade=transition["xfade"],
            target_duration=req.target_duration_seconds,
            max_clip_seconds=max_clip,
        )
        db.update_job(
            job_id,
            clip_count=storyboard.clip_count,
            storyboard_json=storyboard.model_dump(),
            progress=22,
            message=f"Storyboard ready: {storyboard.clip_count} seamless clips locked to 1 visual identity.",
        )

        # Stage 2: Generate each <=10s clip with optional frame-chaining
        veo = VeoEngine(api_key=api_key, model_id=cfg["veo_model"])
        clip_paths = []
        any_sim = False
        prev_last_frame = None

        for i, clip in enumerate(storyboard.clips):
            pct = 24 + int(((i) / max(storyboard.clip_count, 1)) * 40)
            db.update_job(
                job_id,
                stage="rendering",
                progress=pct,
                message=f"Rendering clip {clip.index}/{storyboard.clip_count} ({clip.duration_seconds}s, role: {clip.role})...",
            )
            def _on_clip_progress(msg: str, idx: int = clip.index, p: int = pct) -> None:
                db.update_job(
                    job_id,
                    stage="rendering",
                    progress=p,
                    message=f"Clip {idx}/{storyboard.clip_count}: {msg}",
                )

            local_path, web_url, is_sim = veo.generate_clip(
                job_id=job_id,
                clip_index=clip.index,
                prompt=clip.veo_prompt,
                duration_seconds=clip.duration_seconds,
                reference_frame_path=prev_last_frame if req.use_frame_chaining else None,
                progress_cb=_on_clip_progress,
            )
            clip.clip_path = local_path
            clip.clip_url = web_url
            clip.is_simulation = is_sim
            any_sim = any_sim or is_sim
            clip_paths.append(local_path)

            # Extract closing frame to chain into next clip for seamless continuity
            if req.use_frame_chaining and i < storyboard.clip_count - 1 and not is_sim:
                frame_out = str(CLIPS_DIR / f"{job_id}_clip{clip.index:02d}_end.png")
                extracted = extract_last_frame(local_path, frame_out)
                if extracted:
                    clip.last_frame_path = extracted
                    prev_last_frame = extracted

            db.update_job(job_id, storyboard_json=storyboard.model_dump())

        # Stage 3: Seamless FFmpeg Stitch with xfade rhythm & color grade
        db.update_job(
            job_id,
            stage="stitching",
            progress=68,
            message=f"Stitching {len(clip_paths)} clips with '{transition['name']}' rhythm & color normalization...",
        )
        final_path, final_url = stitch_clips(
            job_id=job_id,
            clip_paths=clip_paths,
            transition_xfade=transition["xfade"],
            transition_duration=transition["duration"],
            color_grade=aesthetic["color_grade"],
        )
        db.update_job(
            job_id,
            video_path=final_path,
            video_url=final_url,
            is_simulation=1 if any_sim else 0,
            progress=78,
        )

        # Stage 4: Market Research & Viral SEO Metadata
        db.update_job(
            job_id,
            stage="research_seo",
            progress=84,
            message="Running market research, title, description, tags & lowercase hashtags...",
        )
        seo_agent = MarketResearchSeoAgent(api_key=api_key, model_name=cfg["text_model"])
        research, metadata = seo_agent.analyze_and_optimize(
            topic=req.topic,
            channel=channel,
            storyboard=storyboard,
        )
        db.update_job(
            job_id,
            research_json=research.model_dump(),
            metadata_json=apply_channel_seo_defaults(metadata.model_dump(), channel),
            progress=90,
        )

        # Stage 5: Eye-Catchy 9:16 Thumbnail Generation
        db.update_job(
            job_id,
            stage="thumbnail",
            progress=94,
            message="Generating eye-catchy high-CTR 9:16 thumbnail...",
        )
        thumb_agent = ThumbnailAgent(api_key=api_key, imagen_model=cfg["imagen_model"])
        thumb_path, thumb_url = thumb_agent.generate(
            job_id=job_id,
            prompt=metadata.thumbnail_prompt,
            hook_text=metadata.thumbnail_hook_text,
            accent_hex=channel.primary_color,
            video_path=final_path if not any_sim else None,
        )

        warnings = []
        if any_sim and getattr(veo, "last_error", None):
            warnings.append(f"Video: {veo.last_error[:140]}")
        if getattr(thumb_agent, "last_error", None):
            warnings.append(f"Thumbnail: {thumb_agent.last_error[:140]}")
        final_msg = (
            f"Preview Mode ({' | '.join(warnings)})"
            if warnings
            else "Ready! Review your stitched Short, thumbnail, and post or schedule it."
        )

        db.update_job(
            job_id,
            status="completed",
            stage="done",
            progress=100,
            thumbnail_path=thumb_path,
            thumbnail_url=thumb_url,
            message=final_msg,
        )
    except Exception as e:
        logger.exception(f"Pipeline failed for job {job_id}: {e}")
        db.update_job(
            job_id,
            status="failed",
            stage="error",
            error=str(e),
            message=f"Generation failed: {e}",
        )
    finally:
        from .scheduler import run_memory_gc
        run_memory_gc(max_temp_age_seconds=3600)


def run_upload_pipeline(
    job_id: str,
    clip_paths: list,
    channel_id: str = "tech_ai",
    custom_channel_name: str = "",
    custom_niche: str = "",
    custom_tone: str = "",
    user_hint: str = "",
    aesthetic_id: str = "hyper_real",
    transition_id: str = "fade",
    music_path: str = "",
    music_volume: float = 0.25,
    custom_thumbnail_path: str = "",
    auto_publish: bool = False,
    privacy_status: str = "public",
    contains_synthetic_media: bool = True,
) -> None:
    """Free-tier friendly workflow for clips generated in Gemini / Flow web app:
    1. Stitch uploaded clips seamlessly with FFmpeg (+ optional music track)
    2. Upload stitched video to `gemini-4-hydrogen` (Free Tier) to watch & analyze
    3. Generate viral SEO metadata + suitable music recommendation
    4. Build eye-catchy 9:16 thumbnail from best video frame (or uploaded image)
    """
    from .video_analyzer_seo import VideoAnalyzerSeoAgent
    from .video_stitcher import mix_background_music, probe_clip

    try:
        cfg = get_effective_settings()
        api_key = cfg["api_key"] or None
        text_model = cfg["text_model"]
        req_stub = GenerateRequest(
            topic=user_hint or "Uploaded Short",
            channel_id=channel_id,
            custom_channel_name=custom_channel_name or None,
            custom_niche=custom_niche or None,
            custom_tone=custom_tone or None,
        )
        channel = _resolve_channel(req_stub)
        aesthetic = _lookup(VISUAL_AESTHETICS, aesthetic_id)
        transition = _lookup(TRANSITION_STYLES, transition_id)

        # Stage 1: Stitch uploaded clips
        db.update_job(
            job_id,
            stage="stitching",
            progress=22,
            message=f"Stitching {len(clip_paths)} uploaded clip(s) seamlessly with '{transition['name']}'...",
        )
        final_path, final_url = stitch_clips(
            job_id=job_id,
            clip_paths=clip_paths,
            transition_xfade=transition["xfade"],
            transition_duration=transition["duration"],
            color_grade=aesthetic["color_grade"],
        )

        # Optional background music mixing
        if music_path and Path(music_path).exists():
            db.update_job(job_id, progress=40, message="Mixing background music track with smooth fades...")
            mixed_path = str(Path(final_path).with_name(f"{job_id}_final_music.mp4"))
            result_path = mix_background_music(final_path, music_path, mixed_path, music_volume)
            if result_path == mixed_path:
                final_path = mixed_path
                final_url = f"/storage/videos/{job_id}_final_music.mp4"

        actual_dur, _ = probe_clip(final_path)
        actual_dur_int = max(5, int(round(actual_dur)))

        db.update_job(
            job_id,
            video_path=final_path,
            video_url=final_url,
            target_duration=actual_dur_int,
            is_simulation=0,
            progress=52,
        )

        # Stage 2: Free-Tier Gemini 4 Hydrogen actually watches the video
        db.update_job(
            job_id,
            stage="research_seo",
            progress=65,
            message=f"Watching video with {text_model} for market research, SEO & music cues...",
        )
        analyzer = VideoAnalyzerSeoAgent(api_key=api_key, model_name=text_model)
        research, metadata, extras = analyzer.analyze_video(
            video_path=final_path,
            channel=channel,
            user_hint=user_hint,
            duration_seconds=actual_dur_int,
        )

        research_dict = research.model_dump()
        research_dict["visual_analysis"] = extras.get("visual_analysis", {})
        research_dict["music_recommendation"] = extras.get("music_recommendation", {})

        db.update_job(
            job_id,
            research_json=research_dict,
            metadata_json=apply_channel_seo_defaults(metadata.model_dump(), channel),
            progress=85,
        )

        # Stage 3: Build 9:16 thumbnail from best frame of ACTUAL video (or user image)
        db.update_job(
            job_id,
            stage="thumbnail",
            progress=92,
            message="Creating eye-catchy 9:16 thumbnail from your video...",
        )
        from PIL import Image
        from ..config import TARGET_HEIGHT, TARGET_WIDTH, THUMBNAILS_DIR

        thumb_agent = ThumbnailAgent(api_key=None)  # Zero paid image API calls!
        best_sec = float(extras.get("visual_analysis", {}).get("best_thumbnail_second", 1.8) or 1.8)
        best_sec = max(0.2, min(best_sec, max(actual_dur - 0.3, 0.3)))

        if custom_thumbnail_path and Path(custom_thumbnail_path).exists():
            out_thumb = THUMBNAILS_DIR / f"{job_id}_thumb.png"
            img = Image.open(custom_thumbnail_path).convert("RGB")
            img = thumb_agent._cover_resize(img, TARGET_WIDTH, TARGET_HEIGHT)
            img.save(str(out_thumb), format="PNG", optimize=True)
            thumb_path, thumb_url = str(out_thumb), f"/storage/thumbnails/{job_id}_thumb.png"
        else:
            from .video_stitcher import extract_thumbnail_frame
            raw_frame = str(THUMBNAILS_DIR / f"{job_id}_raw_frame.png")
            extracted = extract_thumbnail_frame(final_path, raw_frame, at_seconds=best_sec)
            if extracted and Path(extracted).exists():
                out_thumb = THUMBNAILS_DIR / f"{job_id}_thumb.png"
                base = thumb_agent._cover_resize(Image.open(extracted).convert("RGB"), TARGET_WIDTH, TARGET_HEIGHT)
                styled = thumb_agent._apply_viral_overlay(base, metadata.thumbnail_hook_text, channel.primary_color)
                styled.save(str(out_thumb), format="PNG", optimize=True)
                thumb_path, thumb_url = str(out_thumb), f"/storage/thumbnails/{job_id}_thumb.png"
            else:
                thumb_path, thumb_url = thumb_agent.generate(
                    job_id=job_id,
                    prompt="",
                    hook_text=metadata.thumbnail_hook_text,
                    accent_hex=channel.primary_color,
                    video_path=final_path,
                )

        if auto_publish:
            from .video_stitcher import cleanup_job_media
            from .youtube_publisher import YouTubePublisher

            db.update_job(
                job_id,
                stage="publishing",
                progress=97,
                publish_status="publishing",
                message="Auto-publishing directly to YouTube...",
            )
            final_meta = apply_channel_seo_defaults(metadata.model_dump(), channel)
            publisher = YouTubePublisher(channel_id=channel_id)
            if not publisher.is_connected() and YouTubePublisher().is_connected():
                publisher = YouTubePublisher()
            res = publisher.publish_short(
                video_path=final_path,
                title=final_meta.get("title", user_hint or channel.name),
                description=final_meta.get("description", ""),
                tags=final_meta.get("tags", []),
                hashtags=final_meta.get("hashtags", ["#shorts"]),
                category_id=channel.youtube_category_id,
                privacy_status=privacy_status,
                thumbnail_path=thumb_path,
                pinned_comment=final_meta.get("pinned_comment"),
                contains_synthetic_media=contains_synthetic_media,
            )
            cleaned_note = ""
            if not res["simulated"]:
                job_now = db.get_job(job_id) or {"id": job_id, "video_path": final_path, "thumbnail_path": thumb_path}
                removed = cleanup_job_media(job_now)
                cleaned_note = f" (Auto-deleted {removed} local file(s).)"
            db.update_job(
                job_id,
                status="completed",
                stage="done",
                progress=100,
                publish_status="published" if not res["simulated"] else "published_sim",
                privacy_status=privacy_status,
                video_path=None if not res["simulated"] else final_path,
                video_url=None if not res["simulated"] else final_url,
                thumbnail_path=None if not res["simulated"] else thumb_path,
                youtube_video_id=res.get("video_id"),
                youtube_url=res.get("youtube_url"),
                message=f"Auto-published! {res['message']}{cleaned_note}",
            )
        else:
            note = (
                "Needs Review: review SEO & click Publish (auto-deletes after live upload)."
                if not analyzer.last_error
                else f"Needs Review (SEO fallback: {analyzer.last_error[:110]})."
            )
            db.update_job(
                job_id,
                status="completed",
                stage="done",
                progress=100,
                publish_status="needs_review",
                thumbnail_path=thumb_path,
                thumbnail_url=thumb_url,
                message=note,
            )
    except Exception as e:
        logger.exception(f"Upload pipeline failed for job {job_id}: {e}")
        db.update_job(
            job_id,
            status="failed",
            stage="error",
            error=str(e),
            message=f"Processing failed: {e}",
        )
    finally:
        from .scheduler import run_memory_gc
        run_memory_gc(max_temp_age_seconds=3600)
