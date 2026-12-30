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
    """Create a Google GenAI client using the provided key or GEMINI_API_KEY env var."""
    key = (api_key or os.getenv("GEMINI_API_KEY", "")).strip()
    if key:
        return genai.Client(api_key=key)
    return genai.Client()


def generate_json(
    model: str,
    prompt: str,
    api_key: Optional[str] = None,
    temperature: float = 0.7,
    fallback_model: Optional[str] = "gemini-2.5-flash",
    max_output_tokens: int = 900,
) -> Dict[str, Any]:
    """Generate structured JSON fast via `client.models.generate_content` with
    quick retry on 503 and automatic fallback model so the UI never hangs.
    """
    client = get_client(api_key)
    models_to_try = [model]
    if fallback_model and fallback_model != model:
        models_to_try.append(fallback_model)

    last_err: Optional[Exception] = None
    for current_model in models_to_try:
        for attempt in range(2):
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
                text = (response.text or "").strip()
                if text.startswith("```"):
                    lines = text.splitlines()
                    text = "\n".join(
                        lines[1:-1] if lines[-1].strip() == "```" else lines[1:]
                    ).strip()
                return json.loads(text)
            except Exception as e:
                last_err = e
                if _is_non_retryable(e):
                    raise
                if ("503" in str(e) or "UNAVAILABLE" in str(e).upper()) and attempt == 0:
                    logger.warning(f"Gemini {current_model} 503; quick retry in 0.8s...")
                    time.sleep(0.8)
                    continue
                break
    raise last_err  # type: ignore[misc]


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
                        max_output_tokens=1100,
                    ),
                )
                text = (response.text or "").strip()
                if text.startswith("```"):
                    lines = text.splitlines()
                    text = "\n".join(
                        lines[1:-1] if lines[-1].strip() == "```" else lines[1:]
                    ).strip()
                return json.loads(text)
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
