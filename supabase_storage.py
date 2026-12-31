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


def _board_object_path(profile_id: str, call_id: str | None) -> str:
    safe_profile = "".join(c for c in (profile_id or "unknown") if c.isalnum() or c in "-_") or "unknown"
    safe_call = "".join(c for c in (call_id or "latest") if c.isalnum() or c in "-_") or "latest"
    return f"{safe_profile}/{safe_call}.png"


def download_board_png(*, profile_id: str, call_id: str | None) -> bytes | None:
    """Fetch a previously rendered PNG from Supabase Storage so /api/dashboard/board-image
    doesn't have to launch Chromium on every view (and survives ephemeral disk resets)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return None
    object_path = _board_object_path(profile_id, call_id)
    try:
        resp = requests.get(
            f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_BUCKET}/{object_path}",
            headers={
                "apikey": SUPABASE_SERVICE_ROLE_KEY,
                "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
            },
            timeout=10,
        )
        if resp.status_code == 200 and resp.content:
            return resp.content
        return None
    except Exception as exc:  # noqa: BLE001 - cache miss falls back to rendering
        logger.warning("Supabase board-image download raised %s", type(exc).__name__)
        return None


def upload_board_png(png_bytes: bytes, *, profile_id: str, call_id: str | None) -> str | None:
    """Uploads the PNG to the vision-boards bucket, overwriting any prior copy for this
    call_id/profile_id so repeated dashboard views don't pile up duplicate files. Returns the
    public URL on success, None on any failure (logged, never raised)."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return None
    object_path = _board_object_path(profile_id, call_id)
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


def session_deleted(call_id: str) -> bool:
    """True only when the Admin Dashboard's Supabase project is configured and a direct,
    service-role read confirms the participant/session behind this call_id no longer exists
    there (agent_sessions.external_id == call_id), or its board_status is 'failed'/'blocked' —
    i.e. an admin deleted the test participant (or the board was never a real success) from
    Manifest_Agent_Dashboard after the local board job finished but before the 7-day surprise
    email went out. Deliberately defaults to False (never withhold) whenever Supabase isn't
    configured or the check itself fails, so a network hiccup can't silently block every
    legitimate surprise email."""
    if not SUPABASE_URL or not SUPABASE_SERVICE_ROLE_KEY:
        return False
    try:
        resp = requests.get(
            f"{SUPABASE_URL}/rest/v1/agent_sessions",
            params={"external_id": f"eq.{call_id}", "select": "id,board_status"},
            headers={
                "apikey": SUPABASE_SERVICE_ROLE_KEY,
                "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
            },
            timeout=10,
        )
        resp.raise_for_status()
        rows = resp.json()
    except Exception as exc:  # noqa: BLE001 - never block a real delivery over a flaky check
        logger.warning("Supabase session-deleted check raised %s", type(exc).__name__)
        return False
    if not rows:
        return True
    return rows[0].get("board_status") in ("failed", "blocked")
