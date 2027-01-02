"""Unified Google GenAI client helpers following the official
Google AI Studio `client.models.generate_content` Python reference pattern.

Reference:
https://aistudio.google.com/api-reference/generate-content/generate-content?codelanguage=python
"""
import base64
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from google import genai
from google.genai import types

logger = logging.getLogger(__name__)


def _is_non_retryable(err: Exception) -> bool:
    """Return True for auth/quota errors that should not be blindly retried."""
    msg = str(err).upper()
    return any(code in msg for code in ("429", "RESOURCE_EXHAUSTED", "401", "UNAUTHENTICATED", "403", "PERMISSION_DENIED"))


def get_client(api_key: Optional[str] = None) -> genai.Client:
    """Create a Google GenAI client with an explicit 45s timeout so no request
    can hang indefinitely and stall the single-worker queue.
    """
    key = (api_key or os.getenv("GEMINI_API_KEY", "")).strip()
    kwargs: Dict[str, Any] = {}
    if key:
        kwargs["api_key"] = key
    try:
        kwargs["http_options"] = types.HttpOptions(timeout=45000)
    except Exception:
        pass
    return genai.Client(**kwargs)


def _extract_json(text: str) -> Dict[str, Any]:
    """Robustly parse JSON from Gemini responses (handles markdown fences & prose)."""
    s = (text or "").strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines[-1].strip().startswith("```"):
            s = "\n".join(lines[1:-1]).strip()
        else:
            s = "\n".join(lines[1:]).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(s[start : end + 1])
        raise


def _fast_json_config(temperature: float, max_output_tokens: int) -> types.GenerateContentConfig:
    """Build GenerateContentConfig with thinking disabled where supported for 4-8x faster SEO."""
    cfg_kwargs: Dict[str, Any] = {
        "response_mime_type": "application/json",
        "temperature": temperature,
        "max_output_tokens": max_output_tokens,
    }
    try:
        cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    except Exception:
        pass
    return types.GenerateContentConfig(**cfg_kwargs)


def _acquire_gemini_turn():
    """Context manager ensuring strictly 1 Gemini interaction runs at a time,
    followed by automatic memory GC when finished.
    """
    from contextlib import contextmanager
    from .task_queue import gemini_lock
    from .scheduler import run_memory_gc

    @contextmanager
    def _cm():
        with gemini_lock:
            try:
                yield
            finally:
                run_memory_gc(max_temp_age_seconds=3600)

    return _cm()


def generate_json(
    model: str,
    prompt: str,
    api_key: Optional[str] = None,
    temperature: float = 0.8,
    fallback_model: Optional[str] = None,
    max_output_tokens: int = 2048,
) -> Dict[str, Any]:
    """Generate structured JSON FAST via `client.models.generate_content` with
    strict 1-at-a-time concurrency and automatic post-call memory GC.
    """
    from ..config import GEMINI_FALLBACK_MODEL

    env_fb = (fallback_model or GEMINI_FALLBACK_MODEL or os.getenv("GEMINI_FALLBACK_MODEL", "")).strip()
    with _acquire_gemini_turn():
        client = get_client(api_key)
        models_to_try = [model]
        if env_fb and env_fb not in models_to_try:
            models_to_try.append(env_fb)

        last_err: Optional[Exception] = None
        for current_model in models_to_try:
            for attempt in range(2):
                try:
                    cfg = _fast_json_config(temperature, max_output_tokens)
                    try:
                        response = client.models.generate_content(
                            model=current_model,
                            contents=prompt,
                            config=cfg,
                        )
                    except Exception as cfg_err:
                        err_l = str(cfg_err).lower()
                        if any(k in err_l for k in ("thinking", "invalid_argument", "400", "unknown field", "not supported")):
                            logger.info(f"Retrying {current_model} with plain JSON config ({cfg_err})")
                            try:
                                response = client.models.generate_content(
                                    model=current_model,
                                    contents=prompt,
                                    config=types.GenerateContentConfig(
                                        response_mime_type="application/json",
                                        temperature=temperature,
                                        max_output_tokens=max_output_tokens,
                                    ),
                                )
                            except Exception as json_cfg_err:
                                logger.info(f"Retrying {current_model} with minimal config ({json_cfg_err})")
                                response = client.models.generate_content(
                                    model=current_model,
                                    contents=prompt,
                                )
                        else:
                            raise
                    return _extract_json(response.text or "")
                except Exception as e:
                    last_err = e
                    logger.warning(f"generate_json failed on {current_model} (attempt {attempt+1}): {e}")
                    if _is_non_retryable(e):
                        raise
                    if ("503" in str(e) or "UNAVAILABLE" in str(e).upper()) and attempt == 0:
                        time.sleep(0.5)
                        continue
                    break
        raise last_err  # type: ignore[misc]


def analyze_youtube_url_json(
    model: str,
    youtube_url: str,
    prompt: str,
    api_key: Optional[str] = None,
    temperature: float = 0.8,
    max_output_tokens: int = 2048,
) -> Dict[str, Any]:
    """Directly analyze a PUBLIC YouTube video URL with Gemini (1-at-a-time + auto GC)."""
    with _acquire_gemini_turn():
        client = get_client(api_key)
        video_part = types.Part.from_uri(file_uri=youtube_url, mime_type="video/*")
        response = client.models.generate_content(
            model=model,
            contents=[video_part, prompt],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=temperature,
                max_output_tokens=max_output_tokens,
            ),
        )
        return _extract_json(response.text or "")


def analyze_video_json(
    model: str,
    video_path: str,
    prompt: str,
    api_key: Optional[str] = None,
    temperature: float = 0.65,
) -> Dict[str, Any]:
    """Upload a video to Gemini Files API, analyze it with `gemini-4-hydrogen`
    (Free Tier multimodal input -> JSON text output), and ALWAYS delete the
    remote file afterwards so nothing is stored.
    """
    with _acquire_gemini_turn():
        client = get_client(api_key)
        uploaded = None
        try:
            uploaded = client.files.upload(file=str(video_path))
            # Wait for Gemini to finish processing video frames (faster polling)
            for _ in range(45):
                state = str(getattr(uploaded, "state", "") or "").upper()
                if "ACTIVE" in state:
                    break
                if "FAILED" in state:
                    raise RuntimeError(f"Gemini video processing failed: {state}")
                time.sleep(1.2)
                uploaded = client.files.get(name=uploaded.name)
            else:
                raise TimeoutError("Gemini video processing timed out.")

            last_err: Optional[Exception] = None
            for attempt in range(2):
                try:
                    response = client.models.generate_content(
                        model=model,
                        contents=[uploaded, prompt],
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            temperature=temperature,
                            max_output_tokens=4096,
                        ),
                    )
                    return _extract_json(response.text or "")
                except Exception as e:
                    last_err = e
                    if _is_non_retryable(e) or attempt == 1:
                        raise
                    if "503" in str(e) or "UNAVAILABLE" in str(e).upper():
                        time.sleep(0.8)
                        continue
                    raise
            raise last_err  # type: ignore[misc]
        finally:
            if uploaded is not None and getattr(uploaded, "name", None):
                try:
                    client.files.delete(name=uploaded.name)
                except Exception as e:
                    logger.debug(f"Could not delete temp Gemini file {uploaded.name}: {e}")


def generate_image_bytes(
    model: str,
    prompt: str,
    api_key: Optional[str] = None,
) -> Tuple[Optional[bytes], Optional[str]]:
    """Generate an image via `client.models.generate_content`.

    Returns (image_bytes, error_message).
    """
    client = get_client(api_key)
    try:
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE", "TEXT"],
            ),
        )
    except Exception as e:
        # Do not retry auth/quota errors (429/401/403)
        if _is_non_retryable(e):
            raise
        # Retry with minimal generate_content signature matching AI Studio docs
        response = client.models.generate_content(
            model=model,
            contents=prompt,
        )

    for candidate in getattr(response, "candidates", None) or []:
        content = getattr(candidate, "content", None)
        for part in getattr(content, "parts", None) or []:
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                data = inline.data
                if isinstance(data, str):
                    data = base64.b64decode(data)
                return data, None

    return None, f"Model '{model}' responded without image data."


def generate_video_via_content(
    model: str,
    prompt: str,
    api_key: Optional[str] = None,
    reference_frame_path: Optional[str] = None,
) -> Tuple[Optional[bytes], Optional[str]]:
    """Attempt direct video generation via `client.models.generate_content`.

    Supports multimodal input (text + optional PIL reference frame) following
    the exact Google AI Studio Python reference pattern.
    """
    client = get_client(api_key)
    contents: Any = prompt
    if reference_frame_path and Path(reference_frame_path).exists():
        from PIL import Image
        contents = [prompt, Image.open(reference_frame_path)]

    response = client.models.generate_content(
        model=model,
        contents=contents,
    )
    for candidate in getattr(response, "candidates", None) or []:
        content = getattr(candidate, "content", None)
        for part in getattr(content, "parts", None) or []:
            inline = getattr(part, "inline_data", None)
            mime = str(getattr(inline, "mime_type", "") or "").lower()
            if inline and getattr(inline, "data", None) and ("video" in mime or "mp4" in mime):
                data = inline.data
                if isinstance(data, str):
                    data = base64.b64decode(data)
                return data, None

    return None, f"Model '{model}' did not return inline video bytes via generate_content."
