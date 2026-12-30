"""Free-Tier Video Analyzer, Market Researcher, SEO & Music Director Agent.

Uploads your stitched Gemini/Flow video directly to `gemini-4-hydrogen`
(Free Tier multimodal input -> text output), watches the real frames,
and generates viral SEO metadata + suitable music recommendations.
"""
import logging
from typing import Any, Dict, Optional, Tuple
from ..models.channel import ChannelProfile
from ..models.schemas import MarketResearchData, ViralMetadata
from .gemini_client import analyze_video_json

logger = logging.getLogger(__name__)


class VideoAnalyzerSeoAgent:
    def __init__(self, api_key: Optional[str] = None, model_name: str = "gemini-4-hydrogen"):
        self.api_key = api_key
        self.model_name = model_name
        self.last_error: Optional[str] = None

    def analyze_video(
        self,
        video_path: str,
        channel: ChannelProfile,
        user_hint: str = "",
        duration_seconds: int = 30,
    ) -> Tuple[MarketResearchData, ViralMetadata, Dict[str, Any]]:
        """Analyze actual video file and return (research, metadata, music_and_visual_insights)."""
        self.last_error = None
        if self.api_key and len(self.api_key.strip()) > 10:
            try:
                return self._analyze_with_gemini(video_path, channel, user_hint, duration_seconds)
            except Exception as e:
                self.last_error = str(e)
                logger.warning(f"Video analysis with {self.model_name} failed ({e}); using heuristic optimizer.")
        else:
            self.last_error = "No GEMINI_API_KEY configured."

        return self._heuristic(channel, user_hint, duration_seconds)

    def _analyze_with_gemini(
        self,
        video_path: str,
        channel: ChannelProfile,
        user_hint: str,
        duration_seconds: int,
    ) -> Tuple[MarketResearchData, ViralMetadata, Dict[str, Any]]:
        hint_block = f"\nCREATOR NOTE / TOPIC HINT: {user_hint}" if user_hint.strip() else ""
        prompt = f"""
        You are the world's top YouTube Shorts Viral Strategist, Retention Editor, SEO Engineer, and Music Supervisor.
        Watch this ACTUAL {duration_seconds}-second vertical YouTube Short carefully — analyze every scene, subject, emotion, lighting, pacing, and transition.{hint_block}

        TARGET CHANNEL:
        - Name: {channel.name}
        - Niche: {channel.niche}
        - Target Audience: {channel.target_audience}
        - Channel Tone: {channel.tone}
        - Channel Mandatory Keywords: {", ".join(channel.keywords)}
        - Channel Default Lowercase Hashtags: {" ".join(channel.default_hashtags)}
        - Channel Description Footer/Style: {channel.default_description[:200]}
        - Best Default Hours: {", ".join(channel.best_posting_hours)}

        Generate a complete viral launch package based strictly on what you actually SEE in the video:
        1. `visual_analysis`: concise breakdown of what happens in the video, key emotional shift, and best timestamp (in seconds) for the eye-catchy thumbnail frame.
        2. `music_recommendation`: exact background music guidance so the Short feels magnetic (mood, genre, BPM, YouTube Audio Library search query, suggested SFX cues, recommended volume %).
        3. `research`: viral probability score (80-99), niche trend analysis, 0-3s hook strength, retention psychology, competitor angle, trending factors, and recommended posting windows (HH:MM).
        4. `metadata`:
           - `title`: curiosity-driven, eye-catchy title (<= 60 chars, 1-2 emojis)
           - `description`: high-retention layout (hook line, what viewers see, CTA, lowercase hashtags)
           - `tags`: 14-20 high-volume YouTube search tags relevant to the ACTUAL video
           - `hashtags`: 6-8 hashtags, STRICTLY LOWERCASE (must include #shorts)
           - `pinned_comment`: comment question engineered to spark replies
           - `call_to_action`: short subscribe/loop CTA
           - `thumbnail_hook_text`: 2-4 ultra-bold punchy words for the thumbnail overlay

        Return ONLY valid JSON:
        {{
            "visual_analysis": {{
                "summary": "string describing what happens in the video",
                "hook_strength": "string evaluating opening 3 seconds",
                "mood_and_energy": "string",
                "best_thumbnail_second": 1.8
            }},
            "music_recommendation": {{
                "genre": "string",
                "mood": "string",
                "bpm": 120,
                "youtube_audio_library_query": "string exact keywords to search in YouTube Audio Library",
                "sfx_cues": ["string", "string"],
                "mix_volume_percent": 22
            }},
            "research": {{
                "niche_analysis": "string",
                "viral_hook_type": "string",
                "retention_psychology": "string",
                "target_demographic_fit": "string",
                "competitor_angle": "string",
                "viral_probability_score": 94,
                "recommended_posting_windows": ["12:00", "18:00", "21:00"],
                "trending_factors": ["string"]
            }},
            "metadata": {{
                "title": "string",
                "description": "string",
                "tags": ["string"],
                "hashtags": ["#shorts", "#viral"],
                "pinned_comment": "string",
                "call_to_action": "string",
                "thumbnail_hook_text": "string",
                "thumbnail_prompt": "string"
            }}
        }}
        """

        data = analyze_video_json(
            model=self.model_name,
            video_path=video_path,
            prompt=prompt,
            api_key=self.api_key,
            temperature=0.65,
        )

        research = MarketResearchData(**data.get("research", {}))
        meta_raw = data.get("metadata", {})
        hashtags = [
            (h if h.startswith("#") else f"#{h}").lower().replace(" ", "")
            for h in meta_raw.get("hashtags", [])
        ]
        if "#shorts" not in hashtags:
            hashtags.insert(0, "#shorts")
        meta_raw["hashtags"] = list(dict.fromkeys(hashtags))
        metadata = ViralMetadata(**meta_raw)

        extras = {
            "visual_analysis": data.get("visual_analysis", {}),
            "music_recommendation": data.get("music_recommendation", {}),
        }
        return research, metadata, extras

    def _heuristic(
        self, channel: ChannelProfile, user_hint: str, duration_seconds: int
    ) -> Tuple[MarketResearchData, ViralMetadata, Dict[str, Any]]:
        topic = (user_hint or channel.niche).strip()
        clean = topic.title()
        words = [w for w in clean.split() if len(w) > 2]
        slug = "".join(ch for ch in topic.lower() if ch.isalnum())[:16] or "viral"
        hashtags = list(dict.fromkeys(["#shorts", "#viral", f"#{slug}", "#trending", "#fyp", "#explore"]))
        tags = list(dict.fromkeys([topic.lower(), channel.niche.lower(), "youtube shorts", "viral shorts", *channel.keywords]))

        research = MarketResearchData(
            niche_analysis=f"High engagement potential in '{channel.niche}' for {duration_seconds}s cohesive vertical Shorts.",
            viral_hook_type="Visual Pattern Interrupt in the opening 2 seconds.",
            retention_psychology="Keep tight cuts and strong background audio energy to push replays above 100%.",
            target_demographic_fit=f"Matched to {channel.target_audience}.",
            competitor_angle="Custom Gemini/Flow cinematic visuals outperform generic stock edits.",
            viral_probability_score=91,
            recommended_posting_windows=channel.best_posting_hours,
            trending_factors=["Custom AI cinema footage", "Lowercase Shorts hashtags", "Matched music rhythm"],
        )
        title = f"{' '.join(words[:5])} Will Shock You 🤯"[:60] if words else "Wait Until The End 🤯"
        metadata = ViralMetadata(
            title=title,
            description=f"Watch till the end! {topic}\n\n🔔 Subscribe to {channel.name} for more!\n\n{' '.join(hashtags)}",
            tags=tags,
            hashtags=hashtags,
            pinned_comment="Which moment hit hardest? Comment below 👇",
            call_to_action=f"Subscribe to {channel.name}!",
            thumbnail_hook_text=" ".join(words[:3]).upper() if words else "MUST WATCH",
            thumbnail_prompt="",
        )
        extras = {
            "visual_analysis": {"summary": f"Uploaded Short ({duration_seconds}s) for {channel.name}.", "best_thumbnail_second": 1.8},
            "music_recommendation": {
                "genre": "Cinematic / Atmospheric Bass",
                "mood": channel.tone,
                "bpm": 120,
                "youtube_audio_library_query": f"{channel.niche.split()[0]} cinematic dramatic epic",
                "sfx_cues": ["Deep sub-bass whoosh at 0:00", "Subtle riser before final reveal"],
                "mix_volume_percent": 22,
            },
        }
        return research, metadata, extras
