"""Diagnose Gemini API configuration and make a low-cost text API test."""

import argparse
import os
import sys

from backend import db
from backend.config import GEMINI_API_KEY, GEMINI_TEXT_MODEL


def mask_key(key: str) -> str:
    if not key:
        return "(not configured)"
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}...{key[-4:]}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Gemini API key configuration")
    parser.add_argument("--key", help="Test an explicit key (it is not stored)")
    parser.add_argument("--model", default=GEMINI_TEXT_MODEL, help="Gemini text model")
    args = parser.parse_args()

    db.init_db()
    database_key = db.get_setting("gemini_api_key", "").strip()

    if args.key is not None:
        api_key = args.key.strip()
        source = "explicit --key"
    elif database_key:
        api_key = database_key
        source = "SQLite settings"
    elif GEMINI_API_KEY:
        api_key = GEMINI_API_KEY.strip()
        source = ".env / GEMINI_API_KEY"
    else:
        api_key = ""
        source = "none"

    print(f"Key source: {source}")
    print(f"Key: {mask_key(api_key)}")
    print(f"Length: {len(api_key)}")
    print(f"Model: {args.model}")
    print(f".env key loaded: {'yes' if GEMINI_API_KEY else 'no'}")
    print(f"SQLite key stored: {'yes' if database_key else 'no'}")

    if not api_key:
        print("\nFAIL: No Gemini API key is configured.")
        print("Set GEMINI_API_KEY in .env or enter a key in Settings.")
        return 1

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=args.model,
            contents="Reply with exactly: GEMINI_OK",
            config=types.GenerateContentConfig(
                temperature=0,
                max_output_tokens=16,
            ),
        )
        text = (response.text or "").strip()
        print(f"API response: {text}")
        if text == "GEMINI_OK":
            print("\nSUCCESS: Gemini API key and model are working.")
            return 0
        print("\nWARNING: API call succeeded but the response did not match the test prompt.")
        return 0
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        code = getattr(exc, "code", None)
        message = str(exc).replace(api_key, "[REDACTED]")
        print(f"\nFAIL: Gemini API test failed (status={status or code or 'unknown'})")
        print(message)
        if status in (401, 403) or code in ("401", "403"):
            print("The key is invalid, expired, restricted, or lacks API access.")
        elif status == 429 or code == "429":
            print("Quota or rate limit has been exceeded.")
        elif status == 404 or code == "404":
            print("The model name may be invalid or unavailable to this API key.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
