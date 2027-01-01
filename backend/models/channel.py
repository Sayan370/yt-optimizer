from typing import List, Dict
from pydantic import BaseModel, Field


class ChannelProfile(BaseModel):
    id: str
    name: str
    niche: str
    target_audience: str
    tone: str
    visual_style: str
    camera_preference: str
    hook_style: str
    primary_color: str
    youtube_category_id: str = "22"
    best_posting_hours: List[str] = Field(default_factory=lambda: ["12:00", "18:00", "21:00"])
    keywords: List[str] = Field(default_factory=list)
    default_hashtags: List[str] = Field(default_factory=list)
    default_description: str = ""
    ig_account_id: str = ""
    fb_page_id: str = ""
    meta_access_token: str = ""
    is_custom: bool = False


# Minimal fallback used internally only if no channels exist in SQLite yet.
DEFAULT_CHANNEL = ChannelProfile(
    id="default",
    name="Default Channel",
    niche="Devotional, Spiritual, Gods, Mythology & Sacred Travel",
    target_audience="Viewers interested in devotional, spiritual & travel Shorts",
    tone="Reverent, epic, awe-inspiring, peaceful yet powerful",
    visual_style="Golden divine rays, ancient temples, 8K cinema",
    camera_preference="Slow majestic tilt-up, sweeping drone orbit",
    hook_style="Sacred mystery",
    primary_color="#f59e0b",
    youtube_category_id="19",
    best_posting_hours=["06:30", "12:00", "19:00"],
    keywords=["shorts", "viral", "trending"],
    default_hashtags=["#shorts", "#viral"],
    default_description="",
    is_custom=True,
)

# Built-in presets removed — only channels saved in SQLite are shown & used.
CHANNEL_PRESETS: Dict[str, ChannelProfile] = {}


def get_all_channels() -> List[ChannelProfile]:
    """Return ONLY the user's saved channels from SQLite."""
    from .. import db

    channels: List[ChannelProfile] = []
    try:
        for row in db.list_db_channels():
            channels.append(
                ChannelProfile(
                    id=row["id"],
                    name=row["name"],
                    niche=row.get("niche", ""),
                    target_audience=row.get("target_audience", ""),
                    tone=row.get("tone", ""),
                    visual_style=row.get("visual_style") or "Cinematic 8K photorealism",
                    camera_preference=row.get("camera_preference") or "Smooth cinematic tracking",
                    hook_style=row.get("hook_style") or "Curiosity gap",
                    primary_color=row.get("primary_color") or "#f59e0b",
                    youtube_category_id=str(row.get("youtube_category_id") or "19"),
                    best_posting_hours=row.get("best_posting_hours") or ["06:30", "12:00", "19:00"],
                    keywords=row.get("keywords") or [],
                    default_hashtags=row.get("default_hashtags") or [],
                    default_description=row.get("default_description") or "",
                    ig_account_id=row.get("ig_account_id") or "",
                    fb_page_id=row.get("fb_page_id") or "",
                    meta_access_token=row.get("meta_access_token") or "",
                    is_custom=True,
                )
            )
    except Exception:
        pass
    return channels


def resolve_channel(channel_id: str) -> ChannelProfile:
    """Resolve a saved channel profile by ID from SQLite."""
    all_ch = get_all_channels()
    for ch in all_ch:
        if ch.id == channel_id:
            return ch
    return all_ch[0] if all_ch else DEFAULT_CHANNEL


def build_channel_instructions(channel: ChannelProfile) -> str:
    """Provide the channel profile as BACKGROUND CONTEXT so Gemini understands
    what the channel posts — NEVER copy-pasted verbatim onto every video.
    """
    return (
        "CHANNEL CONTEXT (FOR UNDERSTANDING ONLY — DO NOT COPY-PASTE VERBATIM):\n"
        f"- Channel Name: {channel.name}\n"
        f"- Niche / Theme: {channel.niche or 'General'}\n"
        f"- Target Audience: {channel.target_audience or 'Shorts viewers'}\n"
        f"- Brand Tone & Voice: {channel.tone or 'Engaging, authentic, high-retention'}\n"
        f"- Example Channel Keywords (reference only): {', '.join(channel.keywords) if channel.keywords else '(none set)'}\n"
        f"- Example Channel Hashtags (reference only): {' '.join(channel.default_hashtags) if channel.default_hashtags else '#shorts #viral'}\n"
        f"- Sample Channel Description Style (reference only): {channel.default_description.strip() if channel.default_description else '(none set)'}\n"
        f"- Preferred Posting Windows: {', '.join(channel.best_posting_hours)}\n"
        "IMPORTANT: Analyze BOTH this channel context AND the specific video topic/note/visuals. "
        "Do NOT copy-paste the sample description, keywords, or hashtags verbatim — ONLY reuse a tag "
        "or hashtag from the channel profile/description when it is genuinely relevant to THIS specific video. "
        "Write FRESH, ORIGINAL, video-specific Title, Description, Tags, and strictly lowercase Hashtags "
        "tailored specifically to THIS video to maximize YouTube Shorts SEO, CTR, and virality.\n"
    )


def apply_channel_seo_defaults(meta: Dict, channel: ChannelProfile) -> Dict:
    """Normalize AI-generated SEO metadata WITHOUT copy-pasting channel defaults.

    - Strictly lowercase hashtags (deduplicated, always includes #shorts, max 10)
    - Clean lowercase tags (deduplicated, max 20)
    - Preserves the AI's fresh video-specific description (only appends any missing
      generated hashtags at the bottom if none are present).
    """
    # Hashtags: strictly lowercase, deduplicated, keep AI's video-specific hashtags
    raw_h = list(meta.get("hashtags") or [])
    cleaned_h: List[str] = []
    for h in raw_h:
        s = str(h).strip().lower().replace(" ", "")
        if not s:
            continue
        if not s.startswith("#"):
            s = f"#{s}"
        if s not in cleaned_h:
            cleaned_h.append(s)
    if "#shorts" not in cleaned_h:
        cleaned_h.insert(0, "#shorts")
    meta["hashtags"] = cleaned_h[:10]

    # Tags: clean lowercase, deduplicated, keep AI's video-specific tags
    raw_t = list(meta.get("tags") or [])
    cleaned_t: List[str] = []
    for t in raw_t:
        s = str(t).strip().lower()
        if s and s not in cleaned_t:
            cleaned_t.append(s)
    meta["tags"] = cleaned_t[:20]

    # Description: keep AI's fresh topic-specific description (do NOT copy-paste channel footer)
    desc = str(meta.get("description") or "").strip()
    missing_h = [h for h in meta["hashtags"] if h not in desc.lower()]
    if missing_h:
        desc = f"{desc}\n\n{' '.join(missing_h)}".strip()
    meta["description"] = desc
    return meta
