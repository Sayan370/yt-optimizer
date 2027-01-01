import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env.local")
load_dotenv(BASE_DIR / ".env")

# Storage Paths
STORAGE_DIR = BASE_DIR / "storage"
CLIPS_DIR = STORAGE_DIR / "clips"
VIDEOS_DIR = STORAGE_DIR / "videos"
THUMBNAILS_DIR = STORAGE_DIR / "thumbnails"
AUDIO_DIR = STORAGE_DIR / "audio"
DB_DIR = STORAGE_DIR / "db"
FRONTEND_DIR = BASE_DIR / "frontend"

for d in (CLIPS_DIR, VIDEOS_DIR, THUMBNAILS_DIR, AUDIO_DIR, DB_DIR):
    d.mkdir(parents=True, exist_ok=True)

DB_PATH = DB_DIR / "studio.db"

# Gemini / Video / Image Model Config
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
VEO_MODEL_ID = os.getenv("VEO_MODEL_ID", "gemini-omni-1.2-flash")
GEMINI_TEXT_MODEL = os.getenv("GEMINI_TEXT_MODEL", "gemini-4-hydrogen")
GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash")
IMAGEN_MODEL_ID = os.getenv("IMAGEN_MODEL_ID", "gemini-nano-banana-3")

# Available model presets for the Settings UI
VIDEO_MODEL_PRESETS = [
    {"id": "gemini-omni-1.2-flash", "name": "Gemini Omni 1.2 Flash (Recommended, up to 15s)"},
    {"id": "veo-3.1-generate-001", "name": "Veo 3.1 GA (Vertex AI)"},
    {"id": "veo-3.1-fast-generate-001", "name": "Veo 3.1 Fast GA (Vertex AI)"},
]

IMAGE_MODEL_PRESETS = [
    {"id": "gemini-nano-banana-3", "name": "Nano Banana 3 (Recommended, highest quality)"},
    {"id": "gemini-nano-banana-2.1", "name": "Nano Banana 2.1 (Fast & efficient)"},
    {"id": "imagen-3.0-generate-002", "name": "Imagen 3 (Legacy)"},
]

# Subscription clip limit (seconds per generated clip; default 10s, up to 15s for Omni 1.2)
MAX_CLIP_SECONDS = int(os.getenv("MAX_CLIP_SECONDS", "10"))
DEFAULT_ASPECT_RATIO = "9:16"
TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920
TARGET_FPS = 30

# YouTube Data API v3 OAuth Config
YOUTUBE_CLIENT_SECRET_PATH = BASE_DIR / os.getenv(
    "YOUTUBE_CLIENT_SECRET_PATH", "storage/db/client_secret.json"
)
YOUTUBE_TOKEN_PATH = BASE_DIR / os.getenv(
    "YOUTUBE_TOKEN_PATH", "storage/db/youtube_token.json"
)
YOUTUBE_REDIRECT_URI = os.getenv(
    "YOUTUBE_REDIRECT_URI", "http://localhost:8000/api/youtube/callback"
)
YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]

# Server Config
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))
DEFAULT_TIMEZONE = os.getenv("DEFAULT_TIMEZONE", "UTC")

# Visual Aesthetics for Veo Prompt Engineering
VISUAL_AESTHETICS = [
    {
        "id": "hyper_real",
        "name": "Hyper-Realistic 8K Cinema",
        "tokens": "8k uhd photorealistic cinema, shot on Arri Alexa LF, anamorphic lens, natural film grain, crisp focus, rich volumetric lighting",
        "color_grade": "contrast=1.08:saturation=1.10:brightness=0.01",
    },
    {
        "id": "cyberpunk_neon",
        "name": "Cyberpunk Neon Volumetric",
        "tokens": "futuristic cyberpunk aesthetic, magenta and cyan volumetric neon glow, wet reflections, subtle holographic atmosphere, razor sharp detail",
        "color_grade": "contrast=1.14:saturation=1.22:brightness=-0.01",
    },
    {
        "id": "dark_chiaroscuro",
        "name": "Dark Moody Chiaroscuro",
        "tokens": "dramatic chiaroscuro lighting, deep velvety shadows, warm amber rim light, 35mm film grain, moody psychological cinema",
        "color_grade": "contrast=1.16:saturation=0.92:brightness=-0.03",
    },
    {
        "id": "luxury_commercial",
        "name": "Ultra-Luxury Commercial",
        "tokens": "high-end luxury commercial grade, golden hour glow, obsidian and champagne accents, crystal reflections, silky studio softbox lighting",
        "color_grade": "contrast=1.06:saturation=1.12:brightness=0.02",
    },
    {
        "id": "unreal_celestial",
        "name": "Cosmic Sci-Fi Render",
        "tokens": "deep space celestial render, glowing accretion disk, luminous nebula dust, gravitational lensing, epic cinematic scale",
        "color_grade": "contrast=1.15:saturation=1.20:brightness=-0.02",
    },
]

# FFmpeg xfade transition styles for seamless multi-clip rhythm
TRANSITION_STYLES = [
    {"id": "fade", "name": "Seamless Crossfade", "xfade": "fade", "duration": 0.4},
    {"id": "dissolve", "name": "Cinematic Dissolve", "xfade": "dissolve", "duration": 0.45},
    {"id": "smoothleft", "name": "Whip Pan Left", "xfade": "smoothleft", "duration": 0.32},
    {"id": "smoothright", "name": "Whip Pan Right", "xfade": "smoothright", "duration": 0.32},
    {"id": "fadeblack", "name": "Beat Dip to Black", "xfade": "fadeblack", "duration": 0.35},
    {"id": "zoomin", "name": "Match Zoom Cut", "xfade": "zoomin", "duration": 0.38},
]

# Viral Hook Archetypes
HOOK_ARCHETYPES = [
    {"id": "curiosity_gap", "name": "Curiosity Gap", "desc": "Impossible claim or secret that demands an answer within 3s."},
    {"id": "contrarian_shock", "name": "Contrarian Shock", "desc": "Challenge common belief with a bold, eye-opening reversal."},
    {"id": "fomo_urgency", "name": "Urgency / FOMO", "desc": "Highlight something happening right now that 99% miss."},
    {"id": "infinite_loop", "name": "Seamless Infinite Loop", "desc": "Final line flows seamlessly back into the opening hook."},
]
