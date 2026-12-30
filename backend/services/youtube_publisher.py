"""YouTube Data API v3 OAuth & Short Publishing Service.

Handles:
- Checking OAuth client_secret.json and saved channel token
- Generating Google OAuth consent URL & handling callback
- Uploading Shorts video with title, description, tags, lowercase hashtags
- Uploading custom generated thumbnail
- Native YouTube scheduling (privacyStatus='private' + publishAt ISO-8601 UTC)
- Optional top-level comment posting
"""
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from .. import db
from ..config import (
    DB_DIR,
    YOUTUBE_CLIENT_SECRET_PATH,
    YOUTUBE_REDIRECT_URI,
    YOUTUBE_SCOPES,
    YOUTUBE_TOKEN_PATH,
)

logger = logging.getLogger(__name__)

_OAUTH_VERIFIER_KEY = "youtube_oauth_code_verifier"
_OAUTH_STATE_KEY = "youtube_oauth_state"
_OAUTH_CHANNEL_KEY = "youtube_oauth_channel_id"


def _channel_paths(channel_id: Optional[str]) -> tuple:
    """Return (client_secret_path, token_path) for a specific channel or global default."""
    if not channel_id:
        return YOUTUBE_CLIENT_SECRET_PATH, YOUTUBE_TOKEN_PATH
    safe_id = "".join(c for c in channel_id.strip().lower() if c.isalnum() or c in ("_", "-"))
    ch_dir = DB_DIR / "channels" / safe_id
    ch_dir.mkdir(parents=True, exist_ok=True)
    return ch_dir / "client_secret.json", ch_dir / "youtube_token.json"


def _to_rfc3339_utc(iso_str: str) -> str:
    """Convert ISO datetime string to RFC3339 UTC format expected by YouTube API."""
    s = iso_str.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


class YouTubePublisher:
    def __init__(self, channel_id: Optional[str] = None):
        self.channel_id = (channel_id or "").strip() or None
        self.secret_path, self.token_path = _channel_paths(self.channel_id)

    def is_configured(self) -> bool:
        # Check channel-specific client_secret.json first; allow fallback to global if unset
        return self.secret_path.exists()

    def is_connected(self) -> bool:
        return self.token_path.exists()

    def get_status(self, verify_remote: bool = True) -> Dict[str, Any]:
        status = {
            "app_channel_id": self.channel_id,
            "client_secret_present": self.is_configured(),
            "connected": False,
            "channel_id": None,
            "channel_title": None,
            "client_secret_path": str(self.secret_path),
        }
        if not self.is_connected():
            return status
        if not verify_remote:
            status["connected"] = True
            return status
        try:
            service = self._build_service()
            res = service.channels().list(part="snippet", mine=True).execute()
            items = res.get("items", [])
            if items:
                status["connected"] = True
                status["channel_id"] = items[0]["id"]
                status["channel_title"] = items[0]["snippet"]["title"]
        except Exception as e:
            logger.warning(f"YouTube status check failed ({self.channel_id}): {e}")
            status["error"] = str(e)
        return status

    def get_auth_url(self) -> str:
        if not self.is_configured():
            raise FileNotFoundError(
                f"Upload client_secret.json for this channel first (expected at {self.secret_path})."
            )
        from google_auth_oauthlib.flow import Flow

        flow = Flow.from_client_secrets_file(
            str(self.secret_path),
            scopes=YOUTUBE_SCOPES,
            redirect_uri=YOUTUBE_REDIRECT_URI,
        )
        auth_url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )
        # Persist PKCE code_verifier, state & target channel_id across requests/reloads
        if getattr(flow, "code_verifier", None):
            db.set_setting(_OAUTH_VERIFIER_KEY, flow.code_verifier)
        if state:
            db.set_setting(_OAUTH_STATE_KEY, state)
        db.set_setting(_OAUTH_CHANNEL_KEY, self.channel_id or "")
        return auth_url

    def exchange_code(self, code: str, state: Optional[str] = None) -> Dict[str, Any]:
        from google_auth_oauthlib.flow import Flow

        saved_state = db.get_setting(_OAUTH_STATE_KEY, "")
        code_verifier = db.get_setting(_OAUTH_VERIFIER_KEY, "") or None
        target_ch = db.get_setting(_OAUTH_CHANNEL_KEY, "") or None
        secret_path, token_path = _channel_paths(target_ch)

        flow = Flow.from_client_secrets_file(
            str(secret_path),
            scopes=YOUTUBE_SCOPES,
            state=state or saved_state or None,
            redirect_uri=YOUTUBE_REDIRECT_URI,
        )
        if code_verifier:
            flow.code_verifier = code_verifier
        flow.fetch_token(code=code, code_verifier=code_verifier)

        # Clear one-time PKCE values
        db.set_setting(_OAUTH_VERIFIER_KEY, "")
        db.set_setting(_OAUTH_STATE_KEY, "")
        db.set_setting(_OAUTH_CHANNEL_KEY, "")

        creds = flow.credentials
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")
        return YouTubePublisher(channel_id=target_ch).get_status()

    def disconnect(self) -> None:
        if self.token_path.exists():
            self.token_path.unlink()

    def _build_service(self):
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(
            str(self.token_path), YOUTUBE_SCOPES
        )
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            self.token_path.write_text(creds.to_json(), encoding="utf-8")
        return build("youtube", "v3", credentials=creds)

    def publish_short(
        self,
        video_path: str,
        title: str,
        description: str,
        tags: List[str],
        hashtags: List[str],
        category_id: str = "22",
        privacy_status: str = "public",
        publish_at_iso: Optional[str] = None,
        thumbnail_path: Optional[str] = None,
        pinned_comment: Optional[str] = None,
        contains_synthetic_media: bool = True,
    ) -> Dict[str, Any]:
        """Upload video to YouTube Shorts, set thumbnail, and optionally schedule or comment."""
        clean_hashtags = [
            (h if h.startswith("#") else f"#{h}").lower().replace(" ", "")
            for h in hashtags
        ]
        if "#shorts" not in clean_hashtags:
            clean_hashtags.insert(0, "#shorts")

        # Ensure hashtags appear in description for Shorts discovery
        final_desc = description.strip()
        missing_tags = [h for h in clean_hashtags if h not in final_desc.lower()]
        if missing_tags:
            final_desc = f"{final_desc}\n\n{' '.join(missing_tags)}".strip()

        final_title = title.strip()[:100]

        # Simulation fallback when YouTube OAuth is not connected yet
        if not self.is_connected():
            logger.info(
                f"[SIMULATION] YouTube upload simulated for '{final_title}' "
                f"(privacy={privacy_status}, publish_at={publish_at_iso})"
            )
            return {
                "simulated": True,
                "video_id": None,
                "youtube_url": None,
                "status": "scheduled_youtube" if publish_at_iso else "published",
                "message": "Simulated publish (connect YouTube OAuth in Settings for live posting).",
            }

        from googleapiclient.http import MediaFileUpload

        service = self._build_service()
        status_body: Dict[str, Any] = {
            "privacyStatus": "private" if publish_at_iso else privacy_status,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": bool(contains_synthetic_media),
        }
        if publish_at_iso:
            status_body["publishAt"] = _to_rfc3339_utc(publish_at_iso)

        body = {
            "snippet": {
                "title": final_title,
                "description": final_desc[:5000],
                "tags": [t.strip() for t in tags if t.strip()][:30],
                "categoryId": category_id,
            },
            "status": status_body,
        }

        media = MediaFileUpload(video_path, chunksize=1024 * 1024 * 4, resumable=True, mimetype="video/mp4")
        request = service.videos().insert(part="snippet,status", body=body, media_body=media)
        response = None
        while response is None:
            _, response = request.next_chunk()

        video_id = response["id"]
        youtube_url = f"https://youtube.com/shorts/{video_id}"

        # Set custom eye-catchy thumbnail (convert to JPEG <= 2MB for YouTube API compatibility)
        thumbnail_warning: Optional[str] = None
        if thumbnail_path and Path(thumbnail_path).exists():
            try:
                from PIL import Image

                thumb_jpg = Path(thumbnail_path).with_suffix(".jpg")
                img = Image.open(thumbnail_path).convert("RGB")
                quality = 92
                while quality >= 60:
                    img.save(str(thumb_jpg), format="JPEG", quality=quality, optimize=True)
                    if thumb_jpg.stat().st_size <= 2 * 1024 * 1024:
                        break
                    quality -= 8

                thumb_media = MediaFileUpload(str(thumb_jpg), mimetype="image/jpeg")
                service.thumbnails().set(videoId=video_id, media_body=thumb_media).execute()
                try:
                    thumb_jpg.unlink()
                except Exception:
                    pass
            except Exception as e:
                err_str = str(e)
                logger.warning(f"Thumbnail upload warning for {video_id}: {err_str}")
                if "403" in err_str or "forbidden" in err_str.lower() or "permissions" in err_str.lower():
                    thumbnail_warning = "Thumbnail rejected (verify your YouTube channel at youtube.com/verify)."
                else:
                    thumbnail_warning = f"Thumbnail upload failed: {err_str[:120]}"

        # Optional top-level comment (can only post if public immediately)
        if pinned_comment and not publish_at_iso and privacy_status == "public":
            try:
                service.commentThreads().insert(
                    part="snippet",
                    body={
                        "snippet": {
                            "videoId": video_id,
                            "topLevelComment": {"snippet": {"textOriginal": pinned_comment}},
                        }
                    },
                ).execute()
            except Exception as e:
                logger.warning(f"Comment posting warning for {video_id}: {e}")

        base_msg = "Scheduled natively on YouTube!" if publish_at_iso else "Published live to YouTube!"
        if thumbnail_warning:
            base_msg = f"{base_msg} Note: {thumbnail_warning}"

        return {
            "simulated": False,
            "video_id": video_id,
            "youtube_url": youtube_url,
            "thumbnail_warning": thumbnail_warning,
            "status": "scheduled_youtube" if publish_at_iso else "published",
            "message": base_msg,
        }

    def list_my_videos(
        self,
        max_results: int = 30,
        privacy_filter: tuple = ("unlisted", "private"),
        include_stats: bool = False,
    ) -> List[Dict[str, Any]]:
        """List recent Unlisted / Private / Draft-state videos from the connected YouTube channel.

        Combines both the channel's `uploads` playlist AND `search(forMine=True)`
        so freshly uploaded Private/Draft-state Shorts are also discovered.
        """
        if not self.is_connected():
            return []
        service = self._build_service()
        seen_ids: List[str] = []

        # 1. Channel uploads playlist
        try:
            ch_res = service.channels().list(part="contentDetails", mine=True).execute()
            items = ch_res.get("items", [])
            if items:
                uploads_id = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
                pl_res = (
                    service.playlistItems()
                    .list(part="contentDetails", playlistId=uploads_id, maxResults=min(max_results, 50))
                    .execute()
                )
                for it in pl_res.get("items", []):
                    vid = it.get("contentDetails", {}).get("videoId")
                    if vid and vid not in seen_ids:
                        seen_ids.append(vid)
        except Exception as e:
            logger.warning(f"uploads playlist lookup warning: {e}")

        # 2. search().list(forMine=True) catches private / draft-state uploads omitted from uploads playlist
        try:
            s_res = (
                service.search()
                .list(part="id", forMine=True, type="video", order="date", maxResults=min(max_results, 50))
                .execute()
            )
            for it in s_res.get("items", []):
                vid = it.get("id", {}).get("videoId")
                if vid and vid not in seen_ids:
                    seen_ids.append(vid)
        except Exception as e:
            logger.warning(f"forMine search lookup warning: {e}")

        if not seen_ids:
            return []

        parts = "snippet,status,contentDetails,statistics" if include_stats else "snippet,status,contentDetails"
        results: List[Dict[str, Any]] = []
        # videos().list accepts up to 50 IDs per call
        for i in range(0, len(seen_ids), 50):
            batch = seen_ids[i : i + 50]
            vid_res = (
                service.videos()
                .list(part=parts, id=",".join(batch))
                .execute()
            )
            for v in vid_res.get("items", []):
                status = v.get("status", {})
                privacy = status.get("privacyStatus", "")
                if privacy_filter and privacy not in privacy_filter:
                    continue
                snippet = v.get("snippet", {})
                thumbs = snippet.get("thumbnails", {})
                thumb_url = (
                    thumbs.get("high", {}).get("url")
                    or thumbs.get("medium", {}).get("url")
                    or thumbs.get("default", {}).get("url")
                    or ""
                )
                title = snippet.get("title", "")
                desc = snippet.get("description", "")
                publish_at = status.get("publishAt")
                # Detect likely Studio draft (private, no scheduled time, empty description)
                is_draft = (
                    privacy == "private"
                    and not publish_at
                    and not desc.strip()
                )
                vid_id = v["id"]
                stats = v.get("statistics", {}) if include_stats else {}
                results.append(
                    {
                        "video_id": vid_id,
                        "title": title,
                        "description": desc,
                        "tags": snippet.get("tags", []),
                        "category_id": snippet.get("categoryId", "22"),
                        "privacy_status": privacy,
                        "display_status": "draft" if is_draft else ("scheduled" if publish_at else privacy),
                        "is_draft": is_draft,
                        "publish_at": publish_at,
                        "published_at": snippet.get("publishedAt", ""),
                        "upload_status": status.get("uploadStatus", ""),
                        "duration": v.get("contentDetails", {}).get("duration", ""),
                        "thumbnail_url": thumb_url,
                        "youtube_url": f"https://youtube.com/shorts/{vid_id}",
                        "views": int(stats.get("viewCount", 0) or 0),
                        "likes": int(stats.get("likeCount", 0) or 0),
                        "comments": int(stats.get("commentCount", 0) or 0),
                    }
                )
        results.sort(key=lambda x: x.get("published_at", ""), reverse=True)
        return results

    def update_existing_short(
        self,
        video_id: str,
        title: str,
        description: str,
        tags: List[str],
        hashtags: List[str],
        category_id: str = "22",
        privacy_status: str = "public",
        publish_at_iso: Optional[str] = None,
        thumbnail_path: Optional[str] = None,
        pinned_comment: Optional[str] = None,
        contains_synthetic_media: bool = True,
    ) -> Dict[str, Any]:
        """Update metadata, thumbnail, and privacy/schedule of an already-uploaded
        Unlisted/Private YouTube Short WITHOUT losing its attached YouTube Audio Library sound.
        """
        if not self.is_connected():
            raise RuntimeError("Connect your YouTube channel in Settings first.")

        clean_hashtags = [
            (h if h.startswith("#") else f"#{h}").lower().replace(" ", "")
            for h in hashtags
            if h.strip()
        ]
        if "#shorts" not in clean_hashtags:
            clean_hashtags.insert(0, "#shorts")

        final_desc = description.strip()
        missing = [h for h in clean_hashtags if h not in final_desc.lower()]
        if missing:
            final_desc = f"{final_desc}\n\n{' '.join(missing)}".strip()

        final_title = title.strip()[:100]

        service = self._build_service()
        status_body: Dict[str, Any] = {
            "privacyStatus": "private" if publish_at_iso else privacy_status,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": bool(contains_synthetic_media),
        }
        if publish_at_iso:
            status_body["publishAt"] = _to_rfc3339_utc(publish_at_iso)

        body = {
            "id": video_id,
            "snippet": {
                "title": final_title,
                "description": final_desc[:5000],
                "tags": [t.strip() for t in tags if t.strip()][:30],
                "categoryId": category_id or "22",
            },
            "status": status_body,
        }
        service.videos().update(part="snippet,status", body=body).execute()

        # Optional custom thumbnail (JPEG <= 2MB)
        thumbnail_warning: Optional[str] = None
        if thumbnail_path and Path(thumbnail_path).exists():
            try:
                from PIL import Image
                from googleapiclient.http import MediaFileUpload

                thumb_jpg = Path(thumbnail_path).with_suffix(".jpg")
                img = Image.open(thumbnail_path).convert("RGB")
                quality = 92
                while quality >= 60:
                    img.save(str(thumb_jpg), format="JPEG", quality=quality, optimize=True)
                    if thumb_jpg.stat().st_size <= 2 * 1024 * 1024:
                        break
                    quality -= 8

                service.thumbnails().set(
                    videoId=video_id,
                    media_body=MediaFileUpload(str(thumb_jpg), mimetype="image/jpeg"),
                ).execute()
                try:
                    thumb_jpg.unlink()
                except Exception:
                    pass
            except Exception as e:
                err_str = str(e)
                logger.warning(f"Thumbnail update warning for {video_id}: {err_str}")
                if "403" in err_str or "forbidden" in err_str.lower() or "permissions" in err_str.lower():
                    thumbnail_warning = "Thumbnail rejected (verify your YouTube channel at youtube.com/verify)."
                else:
                    thumbnail_warning = f"Thumbnail upload failed: {err_str[:120]}"

        # Optional top-level comment when immediately public
        if pinned_comment and not publish_at_iso and privacy_status == "public":
            try:
                service.commentThreads().insert(
                    part="snippet",
                    body={
                        "snippet": {
                            "videoId": video_id,
                            "topLevelComment": {"snippet": {"textOriginal": pinned_comment}},
                        }
                    },
                ).execute()
            except Exception as e:
                logger.warning(f"Comment posting warning for {video_id}: {e}")

        msg = (
            f"Updated & scheduled natively on YouTube for {publish_at_iso}!"
            if publish_at_iso
            else f"Updated on YouTube (privacy: {privacy_status})!"
        )
        if thumbnail_warning:
            msg = f"{msg} Note: {thumbnail_warning}"

        return {
            "video_id": video_id,
            "youtube_url": f"https://youtube.com/shorts/{video_id}",
            "thumbnail_warning": thumbnail_warning,
            "message": msg,
        }
