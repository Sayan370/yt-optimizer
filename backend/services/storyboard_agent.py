"""Multi-clip Storyboard & Continuity Agent.

Breaks any requested Short duration (10s-60s) into <=10s clips matching
Gemini Veo subscription limits while locking a shared Style Bible,
visual anchors, camera rhythm, and BPM so all clips stitch into ONE seamless video.
"""
import json
import logging
import math
from typing import List, Optional
from ..config import MAX_CLIP_SECONDS
from ..models.channel import ChannelProfile
from ..models.schemas import ClipSpec, Storyboard, StyleBible

logger = logging.getLogger(__name__)

BEAT_ROLES_MAP = {
    1: ["hook_loop"],
    2: ["hook", "payoff_loop"],
    3: ["hook", "escalation", "payoff_loop"],
    4: ["hook", "buildup", "twist", "payoff_loop"],
    5: ["hook", "buildup", "escalation", "climax", "loop_outro"],
    6: ["hook", "buildup", "escalation", "twist", "climax", "loop_outro"],
}


def plan_clip_durations(target_duration: int, max_clip: int = MAX_CLIP_SECONDS) -> List[int]:
    """Split target duration into balanced clips, each <= max_clip (up to 15s)."""
    max_clip = max(5, min(max_clip, 15))
    target = max(5, min(target_duration, 60))
    if target <= max_clip:
        return [target]
    count = math.ceil(target / max_clip)
    base = target // count
    rem = target % count
    durations = [base + (1 if i < rem else 0) for i in range(count)]
    return [min(d, max_clip) for d in durations]


class StoryboardAgent:
    def __init__(self, api_key: Optional[str] = None, model_name: str = "gemini-2.5-flash"):
        self.api_key = api_key
        self.model_name = model_name

    def plan(
        self,
        topic: str,
        channel: ChannelProfile,
        aesthetic_tokens: str,
        hook_style: str,
        transition_xfade: str,
        target_duration: int,
        max_clip_seconds: int = MAX_CLIP_SECONDS,
    ) -> Storyboard:
        durations = plan_clip_durations(target_duration, max_clip_seconds)
        clip_count = len(durations)
        roles = BEAT_ROLES_MAP.get(clip_count, ["hook"] + ["escalation"] * (clip_count - 2) + ["loop_outro"])

        if self.api_key and len(self.api_key.strip()) > 10:
            try:
                return self._plan_with_gemini(
                    topic, channel, aesthetic_tokens, hook_style,
                    transition_xfade, durations, roles
                )
            except Exception as e:
                logger.warning(f"Storyboard Gemini call failed ({e}); using heuristic planner.")

        return self._heuristic_storyboard(
            topic, channel, aesthetic_tokens, hook_style,
            transition_xfade, durations, roles
        )

    def _plan_with_gemini(
        self,
        topic: str,
        channel: ChannelProfile,
        aesthetic_tokens: str,
        hook_style: str,
        transition_xfade: str,
        durations: List[int],
        roles: List[str],
    ) -> Storyboard:
        from .gemini_client import generate_json

        total = sum(durations)
        clip_spec_hint = "\n".join(
            [f"- Clip {i+1}: role='{roles[i]}', duration={d}s" for i, d in enumerate(durations)]
        )

        prompt = f"""
        You are an elite Film Director and YouTube Shorts Showrunner specializing in seamless multi-clip AI video generation with Google Gemini Veo.
        Gemini Veo has a hard limit of <=10 seconds per clip, so you MUST design {len(durations)} clips that stitch together into ONE continuous, unified {total}-second 9:16 vertical Short.

        TOPIC: {topic}
        CHANNEL: {channel.name} ({channel.niche})
        TONE: {channel.tone}
        AUDIENCE: {channel.target_audience}
        VISUAL AESTHETIC: {aesthetic_tokens}
        CAMERA PREFERENCE: {channel.camera_preference}
        HOOK ARCHETYPE: {hook_style}
        CLIP BREAKDOWN:
        {clip_spec_hint}

        CONTINUITY RULES (CRITICAL so all clips look like 1 video):
        1. Lock a shared `style_bible`: exact color palette, lighting setup, lens/focal length, subject appearance, motion rhythm, audio BPM, and music mood.
        2. Every clip's `veo_prompt` MUST repeat the core visual identity (lighting, color grade, lens, subject look, 9:16 vertical framing) so there is zero style drift between clips.
        3. Every clip's `start_anchor` MUST match the previous clip's `end_anchor` (motion direction, framing, dominant element) for rhythmic continuity.
        4. The final clip's ending must visually and verbally loop back into Clip 1's opening hook.

        Return ONLY valid JSON matching this schema:
        {{
            "hook_3s": "string opening spoken/visual hook",
            "full_voiceover": "string cohesive narration across the full {total}s",
            "retention_loop": "string how the ending flows back into the start",
            "style_bible": {{
                "visual_theme": "string",
                "color_palette": "string",
                "lighting_setup": "string",
                "camera_lens": "string",
                "subject_continuity": "string",
                "motion_rhythm": "string",
                "audio_bpm": 124,
                "music_mood": "string"
            }},
            "clips": [
                {{
                    "index": 1,
                    "role": "hook",
                    "duration_seconds": {durations[0]},
                    "beat_summary": "string",
                    "voiceover_line": "string",
                    "veo_prompt": "string detailed 9:16 Veo prompt including locked style bible tokens",
                    "camera_motion": "string",
                    "start_anchor": "string opening frame composition",
                    "end_anchor": "string closing frame composition for match-cut into next clip"
                }}
            ]
        }}
        """

        data = generate_json(
            model=self.model_name,
            prompt=prompt,
            api_key=self.api_key,
            temperature=0.75,
        )
        sb_style = StyleBible(**data.get("style_bible", {}))
        clips: List[ClipSpec] = []
        raw_clips = data.get("clips", [])
        for i, dur in enumerate(durations):
            rc = raw_clips[i] if i < len(raw_clips) else {}
            clips.append(
                ClipSpec(
                    index=i + 1,
                    role=rc.get("role", roles[i]),
                    duration_seconds=dur,
                    beat_summary=rc.get("beat_summary", f"Beat {i+1} for {topic}"),
                    voiceover_line=rc.get("voiceover_line", ""),
                    veo_prompt=rc.get(
                        "veo_prompt",
                        self._compose_veo_prompt(topic, aesthetic_tokens, sb_style, roles[i], i + 1, len(durations)),
                    ),
                    camera_motion=rc.get("camera_motion", channel.camera_preference),
                    start_anchor=rc.get("start_anchor", "Consistent central focal subject"),
                    end_anchor=rc.get("end_anchor", "Forward motion match-cut"),
                    transition_after=transition_xfade if i < len(durations) - 1 else "none",
                )
            )
        return Storyboard(
            total_duration_seconds=total,
            clip_count=len(clips),
            hook_3s=data.get("hook_3s", f"Wait until you see what really happens with {topic}..."),
            full_voiceover=data.get("full_voiceover", " ".join(c.voiceover_line for c in clips)),
            retention_loop=data.get("retention_loop", "Final frame echoes the opening composition for seamless loop replay."),
            style_bible=sb_style,
            clips=clips,
        )

    def _compose_veo_prompt(
        self, topic: str, aesthetic_tokens: str, style: StyleBible, role: str, idx: int, total: int
    ) -> str:
        return (
            f"Vertical 9:16 cinematic shot, clip {idx} of {total} ({role}) in one continuous sequence. "
            f"Subject: {topic}. {style.subject_continuity}. "
            f"Style: {aesthetic_tokens}. Color palette: {style.color_palette}. "
            f"Lighting: {style.lighting_setup}. Lens: {style.camera_lens}. "
            f"Rhythm: {style.motion_rhythm}. Smooth natural motion, no text overlays, photorealistic continuity."
        )

    def _heuristic_storyboard(
        self,
        topic: str,
        channel: ChannelProfile,
        aesthetic_tokens: str,
        hook_style: str,
        transition_xfade: str,
        durations: List[int],
        roles: List[str],
    ) -> Storyboard:
        style = StyleBible(
            visual_theme=channel.visual_style,
            color_palette=f"Locked primary accent {channel.primary_color} with deep obsidian shadows and crisp highlights",
            lighting_setup="Consistent volumetric rim light with soft atmospheric depth haze across all shots",
            camera_lens="35mm anamorphic prime, f/1.8 shallow depth of field, subtle natural film grain",
            subject_continuity=f"Unified visual world centered on {topic}, maintaining identical textures and environment",
            motion_rhythm="Steady 120 BPM kinetic push, accelerating slightly through transitions",
            audio_bpm=120,
            music_mood=channel.tone,
        )

        role_descriptions = {
            "hook_loop": (f"Instant eye-catching reveal of {topic}", f"Stop scrolling — {topic} isn't what you think."),
            "hook": (f"Thumb-stopping macro opener on {topic}", f"Stop scrolling. What you're about to see about {topic} changes everything."),
            "buildup": (f"Camera pushes deeper revealing hidden layers of {topic}", f"At first glance it looks ordinary, until you zoom closer."),
            "escalation": (f"Dynamic orbital motion exposing the surprising mechanics of {topic}", f"Every second, a hidden chain reaction unfolds right beneath the surface."),
            "twist": (f"Dramatic lighting shift unveiling the unexpected truth of {topic}", f"Here's the part almost nobody realizes until it's too late."),
            "climax": (f"Peak cinematic wide-to-close shot of {topic} at maximum intensity", f"That single moment completely rewrites how we understand it."),
            "payoff_loop": (f"Crisp payoff pulling smoothly back toward the opening frame", f"And once you see it, you can't unsee why..."),
            "loop_outro": (f"Seamless match-move returning to the exact opening composition", f"Which brings us right back to the moment you stopped scrolling."),
        }

        clips: List[ClipSpec] = []
        for i, dur in enumerate(durations):
            role = roles[i]
            beat, vo = role_descriptions.get(role, (f"Scene {i+1} continuing {topic}", f"Next, watch how {topic} evolves."))
            start_a = "Match-frame continuation from previous shot momentum" if i > 0 else "Bold centered subject hook frame"
            end_a = "Smooth forward camera drift matching opening frame" if i == len(durations) - 1 else "Clean kinetic movement toward right-center for seamless transition"
            prompt = (
                f"{self._compose_veo_prompt(topic, aesthetic_tokens, style, role, i + 1, len(durations))} "
                f"Action: {beat}. Camera: {channel.camera_preference}. "
                f"Opening frame: {start_a}. Ending frame: {end_a}."
            )
            clips.append(
                ClipSpec(
                    index=i + 1,
                    role=role,
                    duration_seconds=dur,
                    beat_summary=beat,
                    voiceover_line=vo,
                    veo_prompt=prompt,
                    camera_motion=channel.camera_preference,
                    start_anchor=start_a,
                    end_anchor=end_a,
                    transition_after=transition_xfade if i < len(durations) - 1 else "none",
                )
            )

        return Storyboard(
            total_duration_seconds=sum(durations),
            clip_count=len(clips),
            hook_3s=clips[0].voiceover_line,
            full_voiceover=" ".join(c.voiceover_line for c in clips),
            retention_loop=f"Final clip matches Clip 1's framing and {style.audio_bpm} BPM pulse so viewers replay seamlessly.",
            style_bible=style,
            clips=clips,
        )
