"""Optional Instagram Reels & Facebook Page/Reels publishing via Meta Graph API v21.0.

All credentials are stored per-channel in SQLite and never exposed raw to the frontend.
"""
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
import httpx

logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com/v21.0"


class MetaPublisher:
    def __init__(
        self,
        access_token: str = "",
        ig_account_id: str = "",
        fb_page_id: str = "",
    ):
        self.access_token = (access_token or "").strip()
        self.ig_account_id = (ig_account_id or "").strip()
        self.fb_page_id = (fb_page_id or "").strip()

    @property
    def ig_configured(self) -> bool:
        return bool(self.access_token and self.ig_account_id)

    @property
    def fb_configured(self) -> bool:
        return bool(self.access_token and self.fb_page_id)

    def get_status(self) -> Dict[str, Any]:
        return {
            "ig_configured": self.ig_configured,
            "fb_configured": self.fb_configured,
            "ig_account_id": self.ig_account_id,
            "fb_page_id": self.fb_page_id,
            "has_token": bool(self.access_token),
        }

    def publish_facebook_video(
        self,
        title: str,
        description: str,
        video_path: Optional[str] = None,
        video_url: Optional[str] = None,
        published: bool = True,
    ) -> Dict[str, Any]:
        """Post a video / Reel to the linked Facebook Page."""
        if not self.fb_configured:
            return {"ok": False, "platform": "facebook", "error": "Facebook Page ID or Access Token not configured."}

        url = f"{GRAPH_BASE}/{self.fb_page_id}/videos"
        data = {
            "access_token": self.access_token,
            "title": (title or "")[:255],
            "description": (description or "")[:5000],
            "published": "true" if published else "false",
        }
        try:
            with httpx.Client(timeout=180) as client:
                if video_path and Path(video_path).exists():
                    with open(video_path, "rb") as f:
                        files = {"source": (Path(video_path).name, f, "video/mp4")}
                        resp = client.post(url, data=data, files=files)
                elif video_url and video_url.startswith("http"):
                    data["file_url"] = video_url
                    resp = client.post(url, data=data)
                else:
                    return {"ok": False, "platform": "facebook", "error": "No local video file or public URL provided."}
                payload = resp.json()
                if resp.status_code >= 400 or "error" in payload:
                    err = payload.get("error", {}).get("message", resp.text[:200])
                    return {"ok": False, "platform": "facebook", "error": err}
                return {"ok": True, "platform": "facebook", "video_id": payload.get("id")}
        except Exception as e:
            logger.warning(f"Facebook publish failed: {e}")
            return {"ok": False, "platform": "facebook", "error": str(e)}

    def update_facebook_video(
        self,
        fb_video_id: str,
        title: str,
        description: str,
        published: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Update title, description, or publish state of an existing/draft Facebook video."""
        if not self.fb_configured:
            return {"ok": False, "platform": "facebook", "error": "Facebook not configured."}
        data: Dict[str, Any] = {
            "access_token": self.access_token,
            "title": (title or "")[:255],
            "description": (description or "")[:5000],
        }
        if published is not None:
            data["published"] = "true" if published else "false"
        try:
            with httpx.Client(timeout=45) as client:
                resp = client.post(f"{GRAPH_BASE}/{fb_video_id}", data=data)
                payload = resp.json()
                if resp.status_code >= 400 or "error" in payload:
                    err = payload.get("error", {}).get("message", resp.text[:200])
                    return {"ok": False, "platform": "facebook", "error": err}
                return {"ok": True, "platform": "facebook", "video_id": fb_video_id}
        except Exception as e:
            return {"ok": False, "platform": "facebook", "error": str(e)}

    def list_facebook_drafts(self, limit: int = 15) -> List[Dict[str, Any]]:
        """List recent Facebook Page videos (including drafts/unpublished when supported)."""
        if not self.fb_configured:
            return []
        try:
            with httpx.Client(timeout=30) as client:
                resp = client.get(
                    f"{GRAPH_BASE}/{self.fb_page_id}/videos",
                    params={
                        "access_token": self.access_token,
                        "fields": "id,title,description,published,created_time,length,permalink_url",
                        "limit": limit,
                    },
                )
                payload = resp.json()
                return payload.get("data", []) if resp.status_code < 400 else []
        except Exception as e:
            logger.warning(f"Facebook video list failed: {e}")
            return []

    def publish_instagram_reel(
        self,
        video_url: str,
        caption: str,
        share_to_feed: bool = True,
    ) -> Dict[str, Any]:
        """Create & publish an Instagram Reel from a publicly accessible HTTPS video URL.

        Note: Meta Graph API requires a public HTTPS `video_url` for Reels and does not
        expose an endpoint to edit already-published captions or access app drafts.
        """
        if not self.ig_configured:
            return {"ok": False, "platform": "instagram", "error": "Instagram Account ID or Access Token not configured."}
        if not video_url or not video_url.startswith("https://"):
            return {
                "ok": False,
                "platform": "instagram",
                "error": "Instagram Reels API requires a public HTTPS video URL (host online or paste public link).",
            }

        try:
            with httpx.Client(timeout=90) as client:
                # 1. Create Reel media container
                c_resp = client.post(
                    f"{GRAPH_BASE}/{self.ig_account_id}/media",
                    data={
                        "media_type": "REELS",
                        "video_url": video_url,
                        "caption": (caption or "")[:2200],
                        "share_to_feed": "true" if share_to_feed else "false",
                        "access_token": self.access_token,
                    },
                )
                c_payload = c_resp.json()
                if c_resp.status_code >= 400 or "error" in c_payload:
                    err = c_payload.get("error", {}).get("message", c_resp.text[:200])
                    return {"ok": False, "platform": "instagram", "error": err}
                creation_id = c_payload.get("id")

                # 2. Poll container processing status (up to ~60s)
                for _ in range(12):
                    s_resp = client.get(
                        f"{GRAPH_BASE}/{creation_id}",
                        params={"fields": "status_code", "access_token": self.access_token},
                    )
                    status_code = str(s_resp.json().get("status_code", "")).upper()
                    if status_code == "FINISHED":
                        break
                    if status_code == "ERROR":
                        return {"ok": False, "platform": "instagram", "error": "Instagram rejected/failed processing the video."}
                    time.sleep(5)

                # 3. Publish Reel
                p_resp = client.post(
                    f"{GRAPH_BASE}/{self.ig_account_id}/media_publish",
                    data={"creation_id": creation_id, "access_token": self.access_token},
                )
                p_payload = p_resp.json()
                if p_resp.status_code >= 400 or "error" in p_payload:
                    err = p_payload.get("error", {}).get("message", p_resp.text[:200])
                    return {"ok": False, "platform": "instagram", "error": err}
                return {"ok": True, "platform": "instagram", "media_id": p_payload.get("id")}
        except Exception as e:
            logger.warning(f"Instagram publish failed: {e}")
            return {"ok": False, "platform": "instagram", "error": str(e)}
