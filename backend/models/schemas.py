from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class StyleBible(BaseModel):
    """Locked visual & rhythmic blueprint shared across ALL clips so they look like 1 video."""
    visual_theme: str = ""
    color_palette: str = ""
    lighting_setup: str = ""
    camera_lens: str = ""
    subject_continuity: str = ""
    motion_rhythm: str = ""
    audio_bpm: int = 120
    music_mood: str = ""


class ClipSpec(BaseModel):
    """Specification for a single clip inside a multi-clip Short."""
    index: int
    role: str = ""  # hook, build, escalate, twist, climax, loop_outro
    duration_seconds: int = Field(default=10, ge=5, le=15)
    beat_summary: str = ""
    voiceover_line: str = ""
    veo_prompt: str = ""
    camera_motion: str = ""
    start_anchor: str = ""
    end_anchor: str = ""
    transition_after: str = "fade"
    clip_path: Optional[str] = None
    clip_url: Optional[str] = None
    last_frame_path: Optional[str] = None
    is_simulation: bool = False


class Storyboard(BaseModel):
    total_duration_seconds: int = 30
    clip_count: int = 3
    hook_3s: str = ""
    full_voiceover: str = ""
    retention_loop: str = ""
    style_bible: StyleBible = Field(default_factory=StyleBible)
    clips: List[ClipSpec] = Field(default_factory=list)


class MarketResearchData(BaseModel):
    niche_analysis: str = ""
    viral_hook_type: str = ""
    retention_psychology: str = ""
    target_demographic_fit: str = ""
    competitor_angle: str = ""
    viral_probability_score: int = Field(default=92, ge=0, le=100)
    recommended_posting_windows: List[str] = Field(default_factory=list)
    trending_factors: List[str] = Field(default_factory=list)


class ViralMetadata(BaseModel):
    title: str = ""
    description: str = ""
    tags: List[str] = Field(default_factory=list)
    hashtags: List[str] = Field(default_factory=list)  # Strictly lowercase
    pinned_comment: str = ""
    call_to_action: str = ""
    thumbnail_hook_text: str = ""
    thumbnail_prompt: str = ""


class GenerateRequest(BaseModel):
    topic: str
    channel_id: str = "tech_ai"
    custom_channel_name: Optional[str] = None
    custom_niche: Optional[str] = None
    custom_tone: Optional[str] = None
    custom_audience: Optional[str] = None
    target_duration_seconds: int = Field(default=30, ge=10, le=60)
    aesthetic_id: str = "hyper_real"
    hook_id: str = "curiosity_gap"
    transition_id: str = "fade"
    use_frame_chaining: bool = True
    api_key: Optional[str] = None


class UpdateMetadataRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    hashtags: Optional[List[str]] = None
    pinned_comment: Optional[str] = None


class PublishRequest(BaseModel):
    mode: Literal["now", "schedule"] = "now"
    privacy_status: Literal["public", "unlisted", "private"] = "public"
    scheduled_at: Optional[str] = None  # ISO-8601 datetime string
    timezone: str = "UTC"
    use_native_youtube_schedule: bool = True
    post_pinned_comment: bool = False
    contains_synthetic_media: bool = True  # YouTube "Altered or synthetic content" (AI use) disclosure
    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    hashtags: Optional[List[str]] = None
    pinned_comment: Optional[str] = None


class SettingsUpdateRequest(BaseModel):
    gemini_api_key: Optional[str] = None
    veo_model_id: Optional[str] = None
    gemini_text_model: Optional[str] = None
    imagen_model_id: Optional[str] = None
    max_clip_seconds: Optional[int] = None
