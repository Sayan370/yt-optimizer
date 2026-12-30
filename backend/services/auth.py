"""Zero-dependency secure authentication & 'Remember Me' session cookies.

Uses Python stdlib `hashlib.scrypt` (salted) for password hashing and
HMAC-SHA256 signed HttpOnly cookies persisted with a server secret in SQLite
so 'Remember Me' sessions survive server restarts.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, Optional
from .. import db

SESSION_COOKIE_NAME = "veoshorts_session"
SESSION_TTL_SHORT = 12 * 3600          # 12 hours (Remember Me unchecked)
SESSION_TTL_REMEMBER = 30 * 24 * 3600  # 30 days  (Remember Me checked)


def _get_secret() -> bytes:
    env_secret = os.getenv("AUTH_SECRET", "").strip()
    if env_secret:
        return env_secret.encode("utf-8")
    stored = db.get_setting("auth_secret", "")
    if not stored:
        stored = secrets.token_hex(32)
        db.set_setting("auth_secret", stored)
    return stored.encode("utf-8")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt_b64, dk_b64 = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def ensure_env_admin() -> None:
    """Optionally seed an admin user from ADMIN_USERNAME / ADMIN_PASSWORD env vars."""
    if db.count_users() > 0:
        return
    env_user = os.getenv("ADMIN_USERNAME", "").strip()
    env_pass = os.getenv("ADMIN_PASSWORD", "").strip()
    if env_user and env_pass:
        db.create_user(env_user, hash_password(env_pass))


def create_session_token(username: str, remember_me: bool = False) -> str:
    ttl = SESSION_TTL_REMEMBER if remember_me else SESSION_TTL_SHORT
    payload = {
        "u": username,
        "exp": int(time.time()) + ttl,
        "rem": bool(remember_me),
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(_get_secret(), raw.encode("utf-8"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode().rstrip("=")
    return f"{raw}.{sig_b64}"


def verify_session_token(token: Optional[str]) -> Optional[Dict[str, Any]]:
    if not token or "." not in token:
        return None
    try:
        raw, sig_b64 = token.split(".", 1)
        expected = hmac.new(_get_secret(), raw.encode("utf-8"), hashlib.sha256).digest()
        expected_b64 = base64.urlsafe_b64encode(expected).decode().rstrip("=")
        if not hmac.compare_digest(sig_b64, expected_b64):
            return None
        padded = raw + "=" * (-len(raw) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data
    except Exception:
        return None
