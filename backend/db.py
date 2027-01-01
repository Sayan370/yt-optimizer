import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from .config import DB_PATH


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = get_conn()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                topic TEXT NOT NULL,
                channel_id TEXT NOT NULL,
                channel_name TEXT NOT NULL,
                target_duration INTEGER NOT NULL,
                clip_count INTEGER NOT NULL,
                aesthetic_id TEXT NOT NULL,
                hook_id TEXT NOT NULL,
                transition_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                stage TEXT NOT NULL DEFAULT 'queued',
                progress INTEGER NOT NULL DEFAULT 0,
                message TEXT NOT NULL DEFAULT 'Queued...',
                error TEXT,
                video_url TEXT,
                video_path TEXT,
                thumbnail_url TEXT,
                thumbnail_path TEXT,
                storyboard_json TEXT,
                research_json TEXT,
                metadata_json TEXT,
                is_simulation INTEGER NOT NULL DEFAULT 0,
                publish_status TEXT NOT NULL DEFAULT 'draft',
                privacy_status TEXT NOT NULL DEFAULT 'public',
                scheduled_at TEXT,
                timezone TEXT DEFAULT 'UTC',
                youtube_video_id TEXT,
                youtube_url TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS channels (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                niche TEXT NOT NULL DEFAULT '',
                target_audience TEXT NOT NULL DEFAULT '',
                tone TEXT NOT NULL DEFAULT '',
                visual_style TEXT NOT NULL DEFAULT '',
                camera_preference TEXT NOT NULL DEFAULT '',
                hook_style TEXT NOT NULL DEFAULT '',
                primary_color TEXT NOT NULL DEFAULT '#f59e0b',
                youtube_category_id TEXT NOT NULL DEFAULT '19',
                best_posting_hours_json TEXT NOT NULL DEFAULT '["06:30","12:00","19:00"]',
                keywords_json TEXT NOT NULL DEFAULT '[]',
                default_hashtags_json TEXT NOT NULL DEFAULT '[]',
                default_description TEXT NOT NULL DEFAULT '',
                ig_account_id TEXT NOT NULL DEFAULT '',
                fb_page_id TEXT NOT NULL DEFAULT '',
                meta_access_token TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ai_tasks (
                id TEXT PRIMARY KEY,
                task_type TEXT NOT NULL,
                channel_id TEXT NOT NULL DEFAULT '',
                channel_name TEXT NOT NULL DEFAULT '',
                target_video_id TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'queued',
                message TEXT NOT NULL DEFAULT 'Queued...',
                error TEXT,
                result_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
        # Safe lightweight migrations for existing SQLite databases
        for col_sql in (
            "ALTER TABLE channels ADD COLUMN ig_account_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE channels ADD COLUMN fb_page_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE channels ADD COLUMN meta_access_token TEXT NOT NULL DEFAULT ''",
        ):
            try:
                conn.execute(col_sql)
                conn.commit()
            except Exception:
                pass
    finally:
        conn.close()


def create_job(data: Dict[str, Any]) -> Dict[str, Any]:
    now = _utc_now()
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO jobs (
                id, topic, channel_id, channel_name, target_duration, clip_count,
                aesthetic_id, hook_id, transition_id, status, stage, progress,
                message, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["id"],
                data["topic"],
                data["channel_id"],
                data["channel_name"],
                data["target_duration"],
                data["clip_count"],
                data["aesthetic_id"],
                data["hook_id"],
                data["transition_id"],
                "running",
                "storyboard",
                5,
                "Planning unified multi-clip storyboard...",
                now,
                now,
            ),
        )
        conn.commit()
        # Safe lightweight migrations for existing SQLite databases
        for col_sql in (
            "ALTER TABLE channels ADD COLUMN ig_account_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE channels ADD COLUMN fb_page_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE channels ADD COLUMN meta_access_token TEXT NOT NULL DEFAULT ''",
        ):
            try:
                conn.execute(col_sql)
                conn.commit()
            except Exception:
                pass
    finally:
        conn.close()
    return get_job(data["id"]) or {}


def update_job(job_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    if not fields:
        return get_job(job_id)
    fields["updated_at"] = _utc_now()
    # Serialize JSON dict/list fields automatically
    json_keys = {"storyboard_json", "research_json", "metadata_json"}
    params: List[Any] = []
    sets: List[str] = []
    for k, v in fields.items():
        if k in json_keys and not isinstance(v, (str, type(None))):
            v = json.dumps(v)
        sets.append(f"{k} = ?")
        params.append(v)
    params.append(job_id)

    conn = get_conn()
    try:
        conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", params)
        conn.commit()
        # Safe lightweight migrations for existing SQLite databases
        for col_sql in (
            "ALTER TABLE channels ADD COLUMN ig_account_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE channels ADD COLUMN fb_page_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE channels ADD COLUMN meta_access_token TEXT NOT NULL DEFAULT ''",
        ):
            try:
                conn.execute(col_sql)
                conn.commit()
            except Exception:
                pass
    finally:
        conn.close()
    return get_job(job_id)


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    for key, out_key in (
        ("storyboard_json", "storyboard"),
        ("research_json", "research"),
        ("metadata_json", "metadata"),
    ):
        raw = d.pop(key, None)
        d[out_key] = json.loads(raw) if raw else None
    d["is_simulation"] = bool(d.get("is_simulation", 0))
    return d


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return _row_to_dict(row) if row else None
    finally:
        conn.close()


def list_jobs(limit: int = 50) -> List[Dict[str, Any]]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def list_scheduled_jobs() -> List[Dict[str, Any]]:
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT * FROM jobs
            WHERE publish_status IN ('scheduled', 'scheduled_youtube', 'publishing')
            ORDER BY scheduled_at ASC
            """
        ).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def delete_job(job_id: str) -> bool:
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def get_setting(key: str, default: str = "") -> str:
    conn = get_conn()
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default
    finally:
        conn.close()


def set_setting(key: str, value: str) -> None:
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        conn.commit()
        # Safe lightweight migrations for existing SQLite databases
        for col_sql in (
            "ALTER TABLE channels ADD COLUMN ig_account_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE channels ADD COLUMN fb_page_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE channels ADD COLUMN meta_access_token TEXT NOT NULL DEFAULT ''",
        ):
            try:
                conn.execute(col_sql)
                conn.commit()
            except Exception:
                pass
    finally:
        conn.close()


def count_users() -> int:
    conn = get_conn()
    try:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
        return int(row["cnt"]) if row else 0
    finally:
        conn.close()


def create_user(username: str, password_hash: str) -> Dict[str, Any]:
    now = _utc_now()
    uname = username.strip().lower()
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
            (uname, password_hash, now),
        )
        conn.commit()
        row = conn.execute("SELECT id, username, created_at FROM users WHERE username = ?", (uname,)).fetchone()
        return dict(row) if row else {}
    finally:
        conn.close()


def get_user(username: str) -> Optional[Dict[str, Any]]:
    uname = username.strip().lower()
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _channel_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    d["best_posting_hours"] = json.loads(d.pop("best_posting_hours_json", '["06:30","12:00","19:00"]'))
    d["keywords"] = json.loads(d.pop("keywords_json", "[]"))
    d["default_hashtags"] = json.loads(d.pop("default_hashtags_json", "[]"))
    return d


def list_db_channels() -> List[Dict[str, Any]]:
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM channels ORDER BY updated_at DESC").fetchall()
        return [_channel_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def get_db_channel(channel_id: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM channels WHERE id = ?", (channel_id,)).fetchone()
        return _channel_row_to_dict(row) if row else None
    finally:
        conn.close()


def upsert_db_channel(data: Dict[str, Any]) -> Dict[str, Any]:
    now = _utc_now()
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO channels (
                id, name, niche, target_audience, tone, visual_style, camera_preference,
                hook_style, primary_color, youtube_category_id, best_posting_hours_json,
                keywords_json, default_hashtags_json, default_description,
                ig_account_id, fb_page_id, meta_access_token, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                niche = excluded.niche,
                target_audience = excluded.target_audience,
                tone = excluded.tone,
                visual_style = excluded.visual_style,
                camera_preference = excluded.camera_preference,
                hook_style = excluded.hook_style,
                primary_color = excluded.primary_color,
                youtube_category_id = excluded.youtube_category_id,
                best_posting_hours_json = excluded.best_posting_hours_json,
                keywords_json = excluded.keywords_json,
                default_hashtags_json = excluded.default_hashtags_json,
                default_description = excluded.default_description,
                ig_account_id = excluded.ig_account_id,
                fb_page_id = excluded.fb_page_id,
                meta_access_token = excluded.meta_access_token,
                updated_at = excluded.updated_at
            """,
            (
                data["id"],
                data["name"],
                data.get("niche", ""),
                data.get("target_audience", ""),
                data.get("tone", ""),
                data.get("visual_style", ""),
                data.get("camera_preference", ""),
                data.get("hook_style", ""),
                data.get("primary_color", "#f59e0b"),
                str(data.get("youtube_category_id", "19")),
                json.dumps(data.get("best_posting_hours", ["06:30", "12:00", "19:00"])),
                json.dumps(data.get("keywords", [])),
                json.dumps(data.get("default_hashtags", [])),
                data.get("default_description", ""),
                data.get("ig_account_id", ""),
                data.get("fb_page_id", ""),
                data.get("meta_access_token", ""),
                now,
            ),
        )
        conn.commit()
        # Safe lightweight migrations for existing SQLite databases
        for col_sql in (
            "ALTER TABLE channels ADD COLUMN ig_account_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE channels ADD COLUMN fb_page_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE channels ADD COLUMN meta_access_token TEXT NOT NULL DEFAULT ''",
        ):
            try:
                conn.execute(col_sql)
                conn.commit()
            except Exception:
                pass
    finally:
        conn.close()
    return get_db_channel(data["id"]) or {}


def delete_db_channel(channel_id: str) -> bool:
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM channels WHERE id = ?", (channel_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _task_row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    raw = d.pop("result_json", None)
    d["result"] = json.loads(raw) if raw else None
    return d


def create_ai_task(data: Dict[str, Any]) -> Dict[str, Any]:
    now = _utc_now()
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO ai_tasks (
                id, task_type, channel_id, channel_name, target_video_id,
                title, status, message, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["id"],
                data["task_type"],
                data.get("channel_id", ""),
                data.get("channel_name", ""),
                data.get("target_video_id", ""),
                data.get("title", "AI Task"),
                "queued",
                data.get("message", "Queued — waiting for current task to finish..."),
                now,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_ai_task(data["id"]) or {}


def update_ai_task(task_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    if not fields:
        return get_ai_task(task_id)
    fields["updated_at"] = _utc_now()
    if "result_json" in fields and not isinstance(fields["result_json"], (str, type(None))):
        fields["result_json"] = json.dumps(fields["result_json"])
    sets = [f"{k} = ?" for k in fields]
    params = list(fields.values()) + [task_id]
    conn = get_conn()
    try:
        conn.execute(f"UPDATE ai_tasks SET {', '.join(sets)} WHERE id = ?", params)
        conn.commit()
    finally:
        conn.close()
    return get_ai_task(task_id)


def get_ai_task(task_id: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT * FROM ai_tasks WHERE id = ?", (task_id,)).fetchone()
        return _task_row_to_dict(row) if row else None
    finally:
        conn.close()


def list_active_ai_tasks() -> List[Dict[str, Any]]:
    """Return all notification-worthy AI tasks (queued, running, needs_action, failed)."""
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT * FROM ai_tasks
            WHERE status IN ('queued', 'running', 'needs_action', 'failed')
            ORDER BY updated_at DESC
            """
        ).fetchall()
        return [_task_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def delete_ai_task(task_id: str) -> bool:
    conn = get_conn()
    try:
        cur = conn.execute("DELETE FROM ai_tasks WHERE id = ?", (task_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def find_active_task_for_video(video_id: str, task_type: str = "") -> Optional[Dict[str, Any]]:
    """Return an existing queued/running task for the same video to prevent duplicates."""
    conn = get_conn()
    try:
        if task_type:
            row = conn.execute(
                """
                SELECT * FROM ai_tasks
                WHERE target_video_id = ? AND task_type = ? AND status IN ('queued', 'running')
                ORDER BY updated_at DESC LIMIT 1
                """,
                (video_id, task_type),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT * FROM ai_tasks
                WHERE target_video_id = ? AND status IN ('queued', 'running')
                ORDER BY updated_at DESC LIMIT 1
                """,
                (video_id,),
            ).fetchone()
        return _task_row_to_dict(row) if row else None
    finally:
        conn.close()


def fail_stale_tasks() -> int:
    """On server startup (e.g. after CI/CD restart), mark any orphaned running/queued
    tasks and jobs as failed so they never appear stuck as 'running' forever.
    """
    now = _utc_now()
    conn = get_conn()
    try:
        c1 = conn.execute(
            """
            UPDATE ai_tasks
            SET status = 'failed',
                error = 'Interrupted by server restart',
                message = 'Interrupted by server restart — dismiss or retry.',
                updated_at = ?
            WHERE status IN ('running', 'queued')
            """,
            (now,),
        ).rowcount
        c2 = conn.execute(
            """
            UPDATE jobs
            SET status = 'failed',
                stage = 'error',
                error = 'Interrupted by server restart',
                message = 'Interrupted by server restart — retry if needed.',
                updated_at = ?
            WHERE status IN ('running', 'queued')
            """,
            (now,),
        ).rowcount
        conn.commit()
        return c1 + c2
    finally:
        conn.close()
