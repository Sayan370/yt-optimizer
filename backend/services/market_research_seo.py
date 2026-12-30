"""Market Research & Viral YouTube Shorts SEO Optimizer Agent."""
import json
import logging
from typing import Optional, Tuple
from ..models.channel import ChannelProfile
from ..models.schemas import MarketResearchData, Storyboard, ViralMetadata

logger = logging.getLogger(__name__)


class MarketResearchSeoAgent:
    def __init__(self, api_key: Optional[str] = None, model_name: str = "gemini-2.5-flash"):
        self.api_key = api_key
        self.model_name = model_name

    def analyze_and_optimize(
        self,
        topic: str,
        channel: ChannelProfile,
        storyboard: Storyboard,
    ) -> Tuple[MarketResearchData, ViralMetadata]:
        if self.api_key and len(self.api_key.strip()) > 10:
            try:
                return self._run_with_gemini(topic, channel, storyboard)
            except Exception as e:
                logger.warning(f"Market/SEO Gemini call failed ({e}); using heuristic optimizer.")
        return self._heuristic(topic, channel, storyboard)

    def _run_with_gemini(
        self, topic: str, channel: ChannelProfile, storyboard: Storyboard
    ) -> Tuple[MarketResearchData, ViralMetadata]:
        from .gemini_client import generate_json

        prompt = f"""
        You are the #1 YouTube Shorts Growth Strategist, Market Researcher & Thumbnail Director.
        We have just stitched a seamless {storyboard.total_duration_seconds}-second ({storyboard.clip_count} clips) vertical Short.

        TOPIC: {topic}
        CHANNEL: {channel.name} ({channel.niche})
        AUDIENCE: {channel.target_audience}
        TONE: {channel.tone}
        CHANNEL MANDATORY KEYWORDS: {", ".join(channel.keywords)}
        CHANNEL DEFAULT LOWERCASE HASHTAGS: {" ".join(channel.default_hashtags)}
        CHANNEL DESCRIPTION FOOTER/STYLE: {channel.default_description[:200]}
        HOOK: {storyboard.hook_3s}
        FULL VOICEOVER: {storyboard.full_voiceover}
        BEST DEFAULT HOURS: {", ".join(channel.best_posting_hours)}

        Produce:
        1. `research`: deep market research, viral score (80-99), retention psychology, competitor angle, trending factors, and recommended posting windows (HH:MM format).
        2. `metadata`:
           - `title`: punchy curiosity-gap title (<= 60 chars, 1-2 emojis max)
           - `description`: hook line, value recap, CTA, plus lowercase hashtags
           - `tags`: 12-18 targeted YouTube search tags
           - `hashtags`: 6-8 hashtags, STRICTLY LOWERCASE (e.g. ["#shorts", "#viral", ...])
           - `pinned_comment`: engaging question that sparks replies
           - `call_to_action`: concise CTA
           - `thumbnail_hook_text`: 2-4 ultra-bold punchy words for the thumbnail overlay (e.g. "IMPOSSIBLE TRUTH")
           - `thumbnail_prompt`: vivid high-contrast 9:16 Imagen 3 prompt designed to maximize click-through rate (no text inside the image)

        Return ONLY valid JSON:
        {{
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

        data = generate_json(
            model=self.model_name,
            prompt=prompt,
            api_key=self.api_key,
            temperature=0.72,
        )
        research = MarketResearchData(**data.get("research", {}))
        meta_raw = data.get("metadata", {})
        cleaned_hashtags = [
            (h if h.startswith("#") else f"#{h}").lower().replace(" ", "")
            for h in meta_raw.get("hashtags", [])
        ]
        if "#shorts" not in cleaned_hashtags:
            cleaned_hashtags.insert(0, "#shorts")
        meta_raw["hashtags"] = cleaned_hashtags
        metadata = ViralMetadata(**meta_raw)
        return research, metadata

    def _heuristic(
        self, topic: str, channel: ChannelProfile, storyboard: Storyboard
    ) -> Tuple[MarketResearchData, ViralMetadata]:
        clean = topic.strip().title()
        words = [w for w in clean.split() if len(w) > 2]
        slug_topic = "".join(ch for ch in topic.lower() if ch.isalnum())[:16] or "trending"
        slug_niche = "".join(ch for ch in channel.niche.lower().split()[0] if ch.isalnum())[:14] or "viral"

        research = MarketResearchData(
            niche_analysis=(
                f"'{channel.niche}' Shorts with cohesive multi-beat pacing ({storyboard.total_duration_seconds}s) "
                "show strong viewer satisfaction and replay signals in feed discovery."
            ),
            viral_hook_type="Curiosity Gap + Visual Pattern Interrupt in the opening 2 seconds.",
            retention_psychology=(
                f"Structured across {storyboard.clip_count} matched clips with escalating stakes and a seamless loop "
                "outro to push Average Percentage Viewed above 100%."
            ),
            target_demographic_fit=f"Engineered directly for {channel.target_audience}.",
            competitor_angle="Outperforms stock-footage Shorts through unified cinema-grade Veo continuity and bold thumbnail framing.",
            viral_probability_score=93,
            recommended_posting_windows=channel.best_posting_hours,
            trending_factors=[
                f"Cohesive {storyboard.total_duration_seconds}s multi-clip rhythm",
                "High-contrast 9:16 custom thumbnail",
                "Lowercase high-volume Shorts hashtags",
                "Comment-triggering pinned question",
            ],
        )

        title = f"The {clean} Secret Nobody Talks About 🤯"
        if len(title) > 60:
            title = f"{' '.join(words[:5])} Explained! 🤯"[:60]

        hashtags = [
            "#shorts",
            "#viral",
            f"#{slug_topic}",
            f"#{slug_niche}",
            "#fyp",
            "#trending",
            "#didyouknow",
        ]
        hashtags = list(dict.fromkeys([h.lower() for h in hashtags]))

        tags = list(dict.fromkeys([
            topic.lower(),
            f"{topic.lower()} explained",
            channel.niche.lower(),
            "youtube shorts",
            "viral shorts",
            "trending",
            *channel.keywords,
        ]))

        cta = f"Subscribe to {channel.name} for daily mind-blowing Shorts!"
        description = (
            f"{storyboard.hook_3s}\n\n"
            f"Watch all {storyboard.total_duration_seconds} seconds of this seamless deep-dive into {topic}.\n\n"
            f"🔔 {cta}\n"
            f"💬 Share your take in the comments!\n\n"
            f"{' '.join(hashtags)}"
        )

        thumb_hook = " ".join((words[:3] if words else ["SHOCKING", "TRUTH"])).upper()
        thumb_prompt = (
            f"Ultra dramatic 9:16 vertical YouTube Shorts thumbnail art depicting {topic}, "
            f"{channel.visual_style}, intense focal subject, glowing rim light accent {channel.primary_color}, "
            "high contrast depth of field, cinematic composition, zero text, eye-catching viral cover"
        )

        metadata = ViralMetadata(
            title=title,
            description=description,
            tags=tags,
            hashtags=hashtags,
            pinned_comment=f"Wait — did you catch that twist about {clean}? Drop your theory below 👇",
            call_to_action=cta,
            thumbnail_hook_text=thumb_hook,
            thumbnail_prompt=thumb_prompt,
        )
        return research, metadata
