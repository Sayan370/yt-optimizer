"""Gemini Veo multi-clip video generation engine.

Supports <=10s clip rendering with optional previous-frame conditioning
so consecutive clips visually connect as one seamless video.
"""
import base64
import logging
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable, Optional, Tuple
from ..config import CLIPS_DIR, DEFAULT_ASPECT_RATIO, MAX_CLIP_SECONDS, TARGET_FPS

logger = logging.getLogger(__name__)

# Fallback color palette for real FFmpeg-generated preview clips
_PREVIEW_COLORS = ["#1e1b4b", "#31103f", "#0f2942", "#1c2541", "#2b193d", "#0b313a"]


class VeoEngine:
    def __init__(self, api_key: Optional[str] = None, model_id: str = "gemini-omni-1.2-flash"):
        self.api_key = api_key
        self.model_id = model_id

    def generate_clip(
        self,
        job_id: str,
        clip_index: int,
        prompt: str,
        duration_seconds: int = 8,
        reference_frame_path: Optional[str] = None,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> Tuple[str, str, bool]:
        """Generate a single clip. Returns (local_path, web_url, is_simulation)."""
        cap = 15 if self.model_id.startswith("gemini-omni") else MAX_CLIP_SECONDS
        duration_seconds = max(5, min(int(duration_seconds), cap))
        filename = f"{job_id}_clip{clip_index:02d}.mp4"
        out_path = CLIPS_DIR / filename
        web_url = f"/storage/clips/{filename}"
        self.last_error: Optional[str] = None

        if self.api_key and len(self.api_key.strip()) > 10:
            try:
                self._call_veo_api(
                    prompt=prompt,
                    duration_seconds=duration_seconds,
                    out_path=out_path,
                    reference_frame_path=reference_frame_path,
                    progress_cb=progress_cb,
                )
                return str(out_path), web_url, False
            except Exception as e:
                self.last_error = str(e)
                logger.warning(f"Video API clip {clip_index} failed ({e}); generating playable preview clip.", exc_info=True)
                if progress_cb:
                    progress_cb(f"Video API fallback on clip {clip_index}: {e}")
        else:
            self.last_error = "No GEMINI_API_KEY configured."

        self._write_simulation_clip(out_path, clip_index, duration_seconds)
        return str(out_path), web_url, True

    def _call_veo_api(
        self,
        prompt: str,
        duration_seconds: int,
        out_path: Path,
        reference_frame_path: Optional[str],
        progress_cb: Optional[Callable[[str], None]],
    ) -> None:
        from .gemini_client import generate_video_via_content, get_client

        # 1. Unified Google AI Studio `client.models.generate_content` approach first
        if not self.model_id.startswith("veo-"):
            try:
                if progress_cb:
                    progress_cb(f"Calling {self.model_id} via generate_content...")
                raw_bytes, _ = generate_video_via_content(
                    model=self.model_id,
                    prompt=f"{prompt} Format: vertical 9:16 YouTube Short, duration ~{min(duration_seconds, 15)}s.",
                    api_key=self.api_key,
                    reference_frame_path=reference_frame_path,
                )
                if raw_bytes:
                    out_path.write_bytes(raw_bytes)
                    return
            except Exception as e:
                err_up = str(e).upper()
                # Fail fast on quota/auth errors instead of trying another slow async endpoint
                if any(c in err_up for c in ("429", "RESOURCE_EXHAUSTED", "401", "UNAUTHENTICATED", "403", "PERMISSION_DENIED")):
                    raise
                logger.info(f"generate_content video path skipped for {self.model_id} ({e}); trying async video API.")

        # 2. Async Interactions API for Gemini Omni models
        if self.model_id.startswith("gemini-omni"):
            self._call_omni_interactions(
                prompt=prompt,
                duration_seconds=duration_seconds,
                out_path=out_path,
                reference_frame_path=reference_frame_path,
                progress_cb=progress_cb,
            )
            return

        # 3. Async generate_videos API for Vertex AI Veo models
        from google.genai import types

        client = get_client(self.api_key)
        config = types.GenerateVideosConfig(
            aspect_ratio=DEFAULT_ASPECT_RATIO,
            duration_seconds=min(duration_seconds, 8),
            number_of_videos=1,
        )

        kwargs = {"model": self.model_id, "prompt": prompt, "config": config}

        # Frame-chaining: pass the previous clip's last frame for seamless visual continuity
        if reference_frame_path and Path(reference_frame_path).exists():
            try:
                img_bytes = Path(reference_frame_path).read_bytes()
                kwargs["image"] = types.Image(image_bytes=img_bytes, mime_type="image/png")
            except Exception as e:
                logger.debug(f"Could not attach reference frame: {e}")

        if progress_cb:
            progress_cb(f"Dispatching to {self.model_id}...")

        operation = client.models.generate_videos(**kwargs)

        polls = 0
        max_polls = 45
        while not operation.done:
            polls += 1
            if progress_cb:
                progress_cb(f"Rendering frames (poll {polls})...")
            time.sleep(5)
            operation = client.operations.get(operation)
            if polls >= max_polls:
                raise TimeoutError("Veo generation timed out after polling limit.")

        if operation.error:
            raise RuntimeError(str(operation.error))

        generated = operation.result.generated_videos[0].video
        if getattr(generated, "video_bytes", None):
            out_path.write_bytes(generated.video_bytes)
        else:
            client.files.download(file=generated)
            generated.save(str(out_path))

    def _call_omni_interactions(
        self,
        prompt: str,
        duration_seconds: int,
        out_path: Path,
        reference_frame_path: Optional[str],
        progress_cb: Optional[Callable[[str], None]],
    ) -> None:
        """Generate video using Gemini Omni 1.2 Flash via the Interactions API."""
        import httpx
        from google import genai

        client = genai.Client(api_key=self.api_key)
        full_prompt = (
            f"{prompt}\n"
            f"Format: vertical 9:16 YouTube Short, duration approximately {min(duration_seconds, 15)} seconds."
        )

        # Build input with optional previous-frame conditioning
        if reference_frame_path and Path(reference_frame_path).exists():
            img_b64 = base64.b64encode(Path(reference_frame_path).read_bytes()).decode("ascii")
            input_payload = [
                {"type": "text", "text": f"Continue seamlessly from this frame. {full_prompt}"},
                {"type": "image", "mime_type": "image/png", "data": img_b64},
            ]
        else:
            input_payload = full_prompt

        if progress_cb:
            progress_cb(f"Submitting to {self.model_id} (Interactions API)...")

        interaction = client.interactions.create(
            model=self.model_id,
            input=input_payload,
            response_format={"type": "video", "delivery": "uri"},
        )
        interaction_id = interaction.id

        current = interaction
        unknown_streak = 0
        for poll in range(1, 25):  # Max 2 min per clip (24 x 5s)
            status = str(getattr(current, "status", "unknown")).lower()
            if status in ("completed", "active", "succeeded", "done"):
                break
            if status in ("failed", "error", "cancelled"):
                raise RuntimeError(f"Omni video generation {status}: {getattr(current, 'error', 'Unknown error')}")
            if status == "unknown":
                unknown_streak += 1
                if unknown_streak >= 3:
                    raise RuntimeError(f"{self.model_id} returned unknown status repeatedly — aborting wait.")
            else:
                unknown_streak = 0
            if progress_cb:
                progress_cb(f"Rendering video with {self.model_id} (poll {poll}/24, status={status})...")
            time.sleep(5)
            current = client.interactions.get(interaction_id)
        else:
            raise TimeoutError(f"{self.model_id} timed out after 2 minutes.")

        # Extract output video URL or inline bytes across SDK wrapper shapes
        video_url = getattr(current, "output_video_url", None)
        if not video_url:
            for out in getattr(current, "outputs", None) or []:
                if getattr(out, "uri", None):
                    video_url = out.uri
                    break
                if getattr(out, "data", None):
                    raw = out.data if isinstance(out.data, bytes) else base64.b64decode(out.data)
                    out_path.write_bytes(raw)
                    return

        if not video_url:
            raise RuntimeError("Omni interaction completed but no video URI/bytes were returned.")

        headers = {"x-goog-api-key": self.api_key} if "googleapis.com" in video_url else {}
        with httpx.Client(follow_redirects=True, timeout=180) as http:
            resp = http.get(video_url, headers=headers)
            resp.raise_for_status()
            out_path.write_bytes(resp.content)

    def _write_simulation_clip(self, out_path: Path, clip_index: int, duration_seconds: int = 5) -> None:
        """Create a REAL, playable 9:16 H.264 MP4 preview clip via FFmpeg (no drawtext crash)."""
        out_path.parent.mkdir(parents=True, exist_ok=True)
        color = _PREVIEW_COLORS[(clip_index - 1) % len(_PREVIEW_COLORS)]
        if shutil.which("ffmpeg"):
            dur = max(3, min(int(duration_seconds), 10))
            cmd_simple = [
                "ffmpeg", "-y",
                "-f", "lavfi", "-i", f"color=c={color}:s=540x960:r={TARGET_FPS}:d={dur}",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                str(out_path),
            ]
            subprocess.run(cmd_simple, capture_output=True, check=True, timeout=30)
            logger.info(f"Created playable preview clip {clip_index} ({dur}s) at {out_path}")
            return

        logger.error("FFmpeg is not installed; cannot generate playable preview clip.")
        out_path.write_bytes(b"")
