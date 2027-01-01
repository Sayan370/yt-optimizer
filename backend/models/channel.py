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
    """Build a unified brand/SEO instruction block from the channel profile so
    every Gemini call (Create, Upload, Unlisted, Boost Public) understands the
    channel's identity, default keywords/tags, hashtags, and description style.
    """
    return (
        "CHANNEL BRAND & DEFAULT INSTRUCTIONS (always follow these):\n"
        f"- Channel Name: {channel.name}\n"
        f"- Niche / Theme: {channel.niche or 'General'}\n"
        f"- Target Audience: {channel.target_audience or 'Shorts viewers'}\n"
        f"- Brand Tone & Voice: {channel.tone or 'Engaging, authentic, high-retention'}\n"
        f"- Default Keywords / Tags: {', '.join(channel.keywords) if channel.keywords else '(none set)'}\n"
        f"- Default Lowercase Hashtags: {' '.join(channel.default_hashtags) if channel.default_hashtags else '#shorts #viral'}\n"
        f"- Default Description Template / Footer: {channel.default_description.strip() if channel.default_description else '(none set)'}\n"
        f"- Preferred Posting Windows: {', '.join(channel.best_posting_hours)}\n"
        "Use the channel's keywords, hashtags, tone, and description style as your baseline "
        "and build viral, topic-specific titles, descriptions, tags, and lowercase hashtags around them.\n"
    )


def apply_channel_seo_defaults(meta: Dict, channel: ChannelProfile) -> Dict:
    """Merge channel default hashtags (strictly lowercase), keywords/tags, and
    default description footer into any generated SEO metadata dictionary.
    """
    # Hashtags: strictly lowercase, always include #shorts + channel defaults
    raw_h = list(meta.get("hashtags") or []) + list(channel.default_hashtags or [])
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

    # Tags: blend AI tags with channel keywords
    raw_t = list(meta.get("tags") or []) + list(channel.keywords or [])
    cleaned_t: List[str] = []
    for t in raw_t:
        s = str(t).strip().lower()
        if s and s not in cleaned_t:
            cleaned_t.append(s)
    meta["tags"] = cleaned_t[:22]

    # Description: append channel default description footer if set & not already present
    desc = str(meta.get("description") or "").strip()
    footer = (channel.default_description or "").strip()
    if footer and footer.lower() not in desc.lower():
        desc = f"{desc}\n\n{footer}".strip()
    missing_h = [h for h in meta["hashtags"] if h not in desc.lower()]
    if missing_h:
        desc = f"{desc}\n\n{' '.join(missing_h)}".strip()
    meta["description"] = desc
    return meta
