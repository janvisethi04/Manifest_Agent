"""Uploads rendered vision-board PNGs to Supabase Storage. Best-effort only — a failed upload
must never break the dashboard image response, since the PNG itself is already served to the
browser regardless of whether the Supabase copy succeeds."""

import logging
import os
import uuid

import requests

logger = logging.getLogger(__name__)

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")
SUPABASE_BUCKET = os.environ.get("SUPABASE_BOARD_BUCKET", "vision-boards")


def upload_board_png(png_bytes: bytes, *, profile_id: str, call_id: str | None) -> str | None:
    """Uploads the PNG to the vision-boards bucket, overwriting any prior copy for this
    call_id/profile_id so repeated dashboard views don't pile up duplicate files. Returns the
    public URL on success, None on any failure (logged, never raised)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return None
    safe_profile = "".join(c for c in (profile_id or "unknown") if c.isalnum() or c in "-_") or "unknown"
    safe_call = "".join(c for c in (call_id or "latest") if c.isalnum() or c in "-_") or "latest"
    object_path = f"{safe_profile}/{safe_call}.png"
    try:
        resp = requests.post(
            f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_BUCKET}/{object_path}",
            headers={
                "apikey": SUPABASE_SERVICE_ROLE_KEY,
                "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
                "Content-Type": "image/png",
                "x-upsert": "true",
            },
            data=png_bytes,
            timeout=15,
        )
        if resp.status_code not in (200, 201):
            logger.warning("Supabase board-image upload failed: %s %s", resp.status_code, resp.text[:200])
            return None
        return f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_BUCKET}/{object_path}"
    except Exception as exc:  # noqa: BLE001 - upload is best-effort, never breaks the response
        logger.warning("Supabase board-image upload raised %s", type(exc).__name__)
        return None
