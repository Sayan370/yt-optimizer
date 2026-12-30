"""Eye-catchy 9:16 YouTube Shorts Thumbnail Generator.

Uses Google Imagen 3 when available; falls back to extracting a sharp frame
from the stitched video or generating a vibrant dark-gradient cover,
then applies bold high-CTR typography & accent framing with Pillow.
"""
import io
import logging
from pathlib import Path
from typing import Optional, Tuple
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from ..config import TARGET_HEIGHT, TARGET_WIDTH, THUMBNAILS_DIR
from .video_stitcher import extract_thumbnail_frame

logger = logging.getLogger(__name__)


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont:
    candidates = [
        "C:/Windows/Fonts/impact.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Impact.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 6:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    return (139, 92, 246)


class ThumbnailAgent:
    def __init__(self, api_key: Optional[str] = None, imagen_model: str = "gemini-nano-banana-3"):
        self.api_key = api_key
        self.imagen_model = imagen_model

    def generate(
        self,
        job_id: str,
        prompt: str,
        hook_text: str,
        accent_hex: str = "#8b5cf6",
        video_path: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Generate a 1080x1920 eye-catchy PNG thumbnail. Returns (local_path, web_url)."""
        filename = f"{job_id}_thumb.png"
        out_path = THUMBNAILS_DIR / filename
        web_url = f"/storage/thumbnails/{filename}"

        base_img: Optional[Image.Image] = None

        # 1. Generate via Nano Banana 3 / Gemini image model or legacy Imagen
        if self.api_key and len(self.api_key.strip()) > 10:
            if self.imagen_model.startswith("imagen-"):
                base_img = self._generate_with_imagen(prompt)
            else:
                base_img = self._generate_with_nano_banana(prompt)

        # 2. Fallback: extract sharp frame from stitched video
        if base_img is None and video_path:
            frame_path = str(THUMBNAILS_DIR / f"{job_id}_raw_frame.png")
            extracted = extract_thumbnail_frame(video_path, frame_path, at_seconds=1.8)
            if extracted and Path(extracted).exists():
                try:
                    base_img = Image.open(extracted).convert("RGB")
                except Exception:
                    base_img = None

        # 3. Fallback: rich stylized gradient canvas
        if base_img is None:
            base_img = self._create_stylized_bg(accent_hex)

        # Resize/crop to exact 9:16
        base_img = self._cover_resize(base_img, TARGET_WIDTH, TARGET_HEIGHT)
        styled = self._apply_viral_overlay(base_img, hook_text, accent_hex)
        styled.save(str(out_path), format="PNG", optimize=True)
        return str(out_path), web_url

    def _generate_with_nano_banana(self, prompt: str) -> Optional[Image.Image]:
        """Generate thumbnail art using the unified `client.models.generate_content` pattern."""
        from .gemini_client import generate_image_bytes

        self.last_error: Optional[str] = None
        full_prompt = (
            f"{prompt}. Vertical 9:16 portrait composition, ultra-sharp, "
            "dramatic cinematic lighting, high-CTR YouTube Shorts thumbnail cover."
        )
        try:
            raw, err = generate_image_bytes(
                model=self.imagen_model,
                prompt=full_prompt,
                api_key=self.api_key,
            )
            if raw:
                return Image.open(io.BytesIO(raw)).convert("RGB")
            self.last_error = err or f"{self.imagen_model} returned no image data."
            return None
        except Exception as e:
            self.last_error = str(e)
            logger.warning(f"Nano Banana thumbnail generation failed ({e}); using fallback.", exc_info=True)
            return None

    def _generate_with_imagen(self, prompt: str) -> Optional[Image.Image]:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=self.api_key)
            res = client.models.generate_images(
                model=self.imagen_model,
                prompt=prompt,
                config=types.GenerateImagesConfig(
                    number_of_images=1,
                    aspect_ratio="9:16",
                ),
            )
            img_bytes = res.generated_images[0].image.image_bytes
            return Image.open(io.BytesIO(img_bytes)).convert("RGB")
        except Exception as e:
            logger.warning(f"Imagen 3 thumbnail generation skipped ({e}); using fallback.")
            return None

    def _create_stylized_bg(self, accent_hex: str) -> Image.Image:
        r, g, b = _hex_to_rgb(accent_hex)
        img = Image.new("RGB", (TARGET_WIDTH, TARGET_HEIGHT), (10, 12, 22))
        draw = ImageDraw.Draw(img)
        # Diagonal luminous gradient bands
        for y in range(0, TARGET_HEIGHT, 6):
            ratio = y / TARGET_HEIGHT
            cr = int(12 + (r * 0.45) * (1 - abs(ratio - 0.38) * 1.6 if abs(ratio - 0.38) < 0.6 else 0))
            cg = int(14 + (g * 0.45) * (1 - abs(ratio - 0.38) * 1.6 if abs(ratio - 0.38) < 0.6 else 0))
            cb = int(26 + (b * 0.55) * (1 - abs(ratio - 0.38) * 1.6 if abs(ratio - 0.38) < 0.6 else 0))
            draw.line([(0, y), (TARGET_WIDTH, y)], fill=(max(0, min(cr, 255)), max(0, min(cg, 255)), max(0, min(cb, 255))), width=6)

        # Glow orb
        glow = Image.new("RGBA", (TARGET_WIDTH, TARGET_HEIGHT), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow)
        gdraw.ellipse((140, 420, 940, 1220), fill=(r, g, b, 110))
        glow = glow.filter(ImageFilter.GaussianBlur(110))
        return Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")

    def _cover_resize(self, img: Image.Image, target_w: int, target_h: int) -> Image.Image:
        sw, sh = img.size
        scale = max(target_w / sw, target_h / sh)
        nw, nh = int(sw * scale), int(sh * scale)
        img = img.resize((nw, nh), Image.Resampling.LANCZOS)
        left = (nw - target_w) // 2
        top = (nh - target_h) // 2
        return img.crop((left, top, left + target_w, top + target_h))

    def _apply_viral_overlay(self, img: Image.Image, hook_text: str, accent_hex: str) -> Image.Image:
        rgba = img.convert("RGBA")
        overlay = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        r, g, b = _hex_to_rgb(accent_hex)

        # Dark bottom gradient for crisp text contrast
        for y in range(int(TARGET_HEIGHT * 0.45), TARGET_HEIGHT):
            alpha = int(220 * ((y - TARGET_HEIGHT * 0.45) / (TARGET_HEIGHT * 0.55)))
            draw.line([(0, y), (TARGET_WIDTH, y)], fill=(5, 7, 15, alpha))

        # Top subtle accent bar
        draw.rectangle([0, 0, TARGET_WIDTH, 16], fill=(r, g, b, 235))

        # Eye-catchy pill badge
        badge_font = _load_bold_font(42)
        badge_text = "MUST WATCH"
        bbox = draw.textbbox((0, 0), badge_text, font=badge_font)
        bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
        bx = (TARGET_WIDTH - bw) // 2
        by = int(TARGET_HEIGHT * 0.62)
        draw.rounded_rectangle([bx - 28, by - 14, bx + bw + 28, by + bh + 18], radius=24, fill=(r, g, b, 245))
        draw.text((bx, by), badge_text, font=badge_font, fill=(255, 255, 255, 255))

        # Wrap hook text to 2 punchy lines
        words = (hook_text or "SHOCKING TRUTH").upper().split()
        lines = []
        if len(words) <= 2:
            lines = [" ".join(words)]
        else:
            mid = max(1, len(words) // 2)
            lines = [" ".join(words[:mid]), " ".join(words[mid:])]

        title_font = _load_bold_font(118)
        y_cursor = by + bh + 52
        for line in lines:
            tb = draw.textbbox((0, 0), line, font=title_font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            tx = (TARGET_WIDTH - tw) // 2
            # Drop shadow + heavy stroke
            draw.text((tx + 6, y_cursor + 8), line, font=title_font, fill=(0, 0, 0, 220))
            draw.text(
                (tx, y_cursor),
                line,
                font=title_font,
                fill=(255, 255, 255, 255),
                stroke_width=6,
                stroke_fill=(0, 0, 0, 255),
            )
            y_cursor += th + 24

        return Image.alpha_composite(rgba, overlay).convert("RGB")
