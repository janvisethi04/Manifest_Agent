import sqlite3
from pathlib import Path
"""Voice Coach dashboard: a per-user page reached via the post-call email's magic link, showing
the user's own vision board, recommendations, a daily practice checklist, and a text debrief chat
with Hero about their own board. Separate cookie/auth from journey.py's onboarding flow — see
dashboard_auth.py for why the two can't share journey.py's one-way-hash cookie scheme."""

import hashlib
import logging
import os
import re

import requests
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from google.genai import types
from pydantic import BaseModel, Field

import admin_overrides
import board_jobs
import board_poster
import supabase_storage
from dashboard_auth import COOKIE, SESSION_TTL_SECONDS, accept_dashboard_token, issue_session_token, \
    log_dashboard_access, revoke_dashboard_token
from dashboard_capture import valid_email
import dashboard_otp
import gemini_fallback
from memory import load_user_memory
from miro_board import _poster_payload
import prompts
import rate_limits
from recommendations import daily_practice

router = APIRouter()
logger = logging.getLogger(__name__)

STATIC_DIR = __import__("pathlib").Path(__file__).resolve().parent / "static"


class ChatMessage(BaseModel):
    message: str = Field(max_length=2000)
    history: list[dict] = Field(default_factory=list, max_length=40)


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)


class LoginVerify(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(pattern=r"^[0-9]{6}$")


def require_coach_profile(request: Request) -> str:
    token = request.cookies.get(COOKIE)
    profile_id = accept_dashboard_token(token, consume=False) if token else None
    if not profile_id:
        raise HTTPException(401, "Your dashboard link has expired. Check your email for a fresh one.")
    return profile_id


def _apply_board_override(profile_id: str, call_id: str | None, board_data: dict) -> dict:
    override = admin_overrides.get_board_override(profile_id, call_id)
    if override and override.get("board_data"):
        return override["board_data"]
    return board_data


def _board_data_for(profile_id: str) -> dict:
    job = board_jobs.latest_for_profile(profile_id) if board_jobs.enabled() else None
    base = job["board_data"] if job and job.get("board_data") else (load_user_memory(profile_id).get("board_data") or {})
    return _apply_board_override(profile_id, None, base)


def _board_status_and_data_for(profile_id: str) -> tuple[str, dict]:
    """Distinguishes a genuinely in-flight board (board_status="preparing") from one that will
    never show up (board_status="none" — no job at all, or the job failed/was withheld/produced
    only a privacy_hold board) from a real, renderable board (board_status="ready"). Collapsing
    all of these into "still being prepared" (the previous behavior) misled users whose session
    never had enough context to generate a board, or whose job outright failed."""
    if not board_jobs.enabled():
        base = load_user_memory(profile_id).get("board_data") or {}
        if not base or base.get("generation_mode") == "privacy_hold":
            return "none", {}
        return "ready", _apply_board_override(profile_id, None, base)
    job = board_jobs.latest_job_for_profile(profile_id)
    if not job:
        # No board_jobs row — either a legacy/manually-saved board (pre-dates the board_jobs
        # queue, e.g. memory.save_board_result) or no board at all.
        base = load_user_memory(profile_id).get("board_data") or {}
        if not base or base.get("generation_mode") == "privacy_hold":
            return "none", {}
        return "ready", _apply_board_override(profile_id, None, base)
    if job["state"] in ("queued", "working"):
        return "preparing", {}
    if job["state"] == "ready":
        board_data = job.get("board_data") or {}
        if board_data and board_data.get("generation_mode") != "privacy_hold":
            return "ready", _apply_board_override(profile_id, None, board_data)
        return "none", {}
    return "none", {}  # failed


def _user_slug(user_name: str | None) -> str:
    """A cosmetic, URL-safe first-name slug for the /sanctuary/{slug} vanity path — purely
    presentational, never a lookup key or credential. Access is still gated entirely by the
    hero_coach cookie (see require_coach_profile/dashboard_auth.py); two users who happen to
    share a first name simply share the same slug text in their own separate, cookie-scoped URLs,
    which is harmless since the slug itself grants nothing."""
    first_name = (user_name or "").strip().split()[0] if (user_name or "").strip() else ""
    slug = re.sub(r"[^a-z0-9]+", "-", first_name.lower()).strip("-")
    return slug or "you"


@router.get("/coach/{token}")
def consume_coach_link(token: str, response: Response, request: Request):
    profile_id = accept_dashboard_token(token, consume=False)
    if not profile_id:
        return RedirectResponse("/?link=expired")
    session_token = issue_session_token(profile_id)
    if not session_token:
        return RedirectResponse("/?link=expired")
    latest_job = board_jobs.latest_for_profile(profile_id) if board_jobs.enabled() else None
    log_dashboard_access(profile_id, call_id=(latest_job or {}).get("call_id"),
                          source="coach_link", ip=request.client.host if request.client else None)
    slug = _user_slug(load_user_memory(profile_id).get("user_name"))
    redirect = RedirectResponse(f"/sanctuary/{slug}")
    # Always overwrite any existing dashboard session cookie — see dashboard_login_verify for why.
    redirect.delete_cookie(COOKIE)
    redirect.set_cookie(COOKIE, session_token, max_age=SESSION_TTL_SECONDS, httponly=True,
                         samesite="lax", secure=request.url.scheme == "https")
    return redirect


@router.get("/sanctuary/{user_slug}")
def sanctuary_page(user_slug: str, request: Request):
    """The dashboard's real, permanent route — a manifestation-themed, personalized-looking URL.
    user_slug is cosmetic only (see _user_slug); the actual access check is identical to the old
    /dashboard route, purely cookie-based, so a guessed or mismatched slug never grants access to
    someone else's board."""
    token = request.cookies.get(COOKIE)
    if not token or not accept_dashboard_token(token, consume=False):
        return FileResponse(STATIC_DIR / "coach-login.html", headers={"Cache-Control": "no-store"})
    return FileResponse(STATIC_DIR / "dashboard.html", headers={"Cache-Control": "no-store"})


@router.post("/api/dashboard/login/request", status_code=202)
def dashboard_login_request(payload: LoginRequest, request: Request):
    email = payload.email.strip().lower()
    if not valid_email(email):
        raise HTTPException(422, "Enter a valid email.")
    remote = request.client.host if request.client else ""
    if not dashboard_otp.request_login_code(email, remote):
        raise HTTPException(429, "Too many login attempts. Try again in a bit.")
    return {"sent": True}


@router.post("/api/dashboard/login/verify")
def dashboard_login_verify(payload: LoginVerify, response: Response, request: Request):
    email = payload.email.strip().lower()
    profile_id = dashboard_otp.verify_login_code(email, payload.code)
    if not profile_id:
        raise HTTPException(401, "That code is invalid or expired.")
    # Defense in depth: never trust profile_id alone — re-confirm the profile this code resolved to
    # actually belongs to the email that was just verified before minting a session for it. Multiple
    # users can share the same first name, so profile_id/name must never substitute for this check.
    profile = load_user_memory(profile_id)
    if (profile.get("email") or "").strip().lower() != email:
        logger.error("Dashboard OTP resolved profile_id=%s with mismatched email; refusing to log in", profile_id)
        raise HTTPException(401, "That code is invalid or expired.")
    session_token = issue_session_token(profile_id)
    if not session_token:
        raise HTTPException(429, "Too many login attempts. Try again in a bit.")
    slug = _user_slug(profile.get("user_name"))
    # Always overwrite any existing dashboard session cookie on login — explicit clear-then-set so a
    # stale cookie from a previous user on a shared browser can never linger past a fresh login.
    response.delete_cookie(COOKIE)
    response.set_cookie(COOKIE, session_token, max_age=SESSION_TTL_SECONDS, httponly=True,
                         samesite="lax", secure=request.url.scheme == "https")
    return {"redirect": f"/sanctuary/{slug}"}


@router.get("/dashboard")
def dashboard_page(request: Request):
    """Kept only for backwards compatibility with already-sent email links/bookmarks — redirects
    straight to the real /sanctuary/{slug} URL rather than serving the page itself."""
    token = request.cookies.get(COOKIE)
    if not token:
        return RedirectResponse("/?link=expired")
    profile_id = accept_dashboard_token(token, consume=False)
    if not profile_id:
        return RedirectResponse("/?link=expired")
    slug = _user_slug(load_user_memory(profile_id).get("user_name"))
    return RedirectResponse(f"/sanctuary/{slug}")



def _profile_ids_for_email(profile_id: str) -> list[str]:
    import json
    from pathlib import Path
    pids = [profile_id]
    try:
        email = (load_user_memory(profile_id).get("email") or "").strip().lower()
    except Exception:
        email = ""
    if not email:
        return pids
    profiles_dir = Path(__file__).resolve().parent / "data" / "profiles"
    if profiles_dir.exists():
        for p in profiles_dir.glob("*.json"):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if (d.get("email") or "").strip().lower() == email:
                    pid = p.stem
                    if pid not in pids:
                        pids.append(pid)
            except Exception:
                pass
    return pids


def _all_boards_for(profile_id: str, call_id: str | None = None):
    import sqlite3, json
    from pathlib import Path
    db_path = Path(__file__).resolve().parent / "data" / "manifest_state.db"
    if not db_path.exists():
        return []
    pids = _profile_ids_for_email(profile_id)
    placeholders = ",".join("?" for _ in pids)
    db = sqlite3.connect(str(db_path))
    try:
        if call_id:
            rows = db.execute(
                f"SELECT call_id, result, available_at FROM board_jobs WHERE profile_id IN ({placeholders}) AND call_id=? AND state='ready' ORDER BY rowid DESC",
                (*pids, call_id),
            ).fetchall()
        else:
            rows = db.execute(
                f"SELECT call_id, result, available_at FROM board_jobs WHERE profile_id IN ({placeholders}) AND state='ready' ORDER BY rowid DESC",
                tuple(pids),
            ).fetchall()
    finally:
        db.close()
    out = []
    for cid, res, avail in rows:
        if not res:
            continue
        try:
            r = json.loads(res)
            bd = r.get("board_data") or r
            if isinstance(bd, dict) and bd.get("generation_mode") != "privacy_hold":
                out.append({"call_id": cid, "board_data": bd, "board_url": r.get("board_url") or bd.get("board_url") or "", "created_at": avail})
        except Exception:
            pass
    return out


def _visible_recommendations(profile_id: str, board_data: dict) -> list[dict]:
    """Shared by the user's own dashboard (/api/dashboard/me) and the admin snapshot
    (/api/admin/dashboard-data) so both ever show the exact same current list — catalog/context
    recs minus anything dismissed, plus admin/user-added custom_* ones."""
    recommendations = board_data.get("recommendations") or __import__("recommendations")._context_fallback_recs(board_data)
    db = _practice_db()
    try:
        dismissed = {row[0] for row in db.execute("SELECT reco_key FROM dismissed_recommendations WHERE profile_id=?", (profile_id,)).fetchall()}
        custom_rows = db.execute(
            "SELECT id, title, url, why_it_fits FROM custom_recommendations WHERE profile_id=? ORDER BY created_at ASC", (profile_id,)
        ).fetchall()
    finally:
        db.close()
    visible = [{**item, "reco_key": _reco_key(item)} for item in recommendations if _reco_key(item) not in dismissed]
    visible += [{"id": rid, "reco_key": rid, "title": title, "url": url, "why_it_fits": why} for rid, title, url, why in custom_rows]
    return visible


@router.get("/api/dashboard/me")
def dashboard_me(request: Request, response: Response, call_id: str | None = None):
    response.headers["Cache-Control"] = "no-store"
    profile_id = require_coach_profile(request)
    profile = load_user_memory(profile_id)
    board_status, board_data = _board_status_and_data_for(profile_id)
    if call_id:
        matched = _all_boards_for(profile_id, call_id=call_id)
        if matched and isinstance(matched[0].get("board_data"), dict):
            board_data = matched[0]["board_data"]
            board_status = "ready"
    board_data = _apply_board_override(profile_id, call_id, board_data)
    visible_recs = _visible_recommendations(profile_id, board_data) if board_status == "ready" else []
    return {
        "user_name": profile.get("user_name", ""),
        "questionnaire": profile.get("questionnaire", {}),
        "board_status": board_status,
        "board_data": {**board_data, "recommendations": visible_recs},
        "daily_practice": _merged_daily_practice(profile_id, board_data) if board_status == "ready" else [],
        "boards": [{"call_id": b["call_id"], "character_name": b["board_data"].get("character_name", ""), "board_url": b["board_url"], "created_at": b.get("created_at")} for b in _all_boards_for(profile_id)] if board_status == "ready" else [],
    }


class CustomRecommendation(BaseModel):
    title: str = Field(max_length=140)
    url: str = Field(max_length=2000)
    why_it_fits: str = Field(default="", max_length=240)


@router.post("/api/dashboard/recommendations")
def add_custom_recommendation(payload: CustomRecommendation, request: Request):
    profile_id = require_coach_profile(request)
    title = payload.title.strip()
    url = payload.url.strip()
    if not title or not url:
        raise HTTPException(400, "Title and link are required.")
    import uuid, time
    rid = "custom_" + uuid.uuid4().hex[:10]
    db = _practice_db()
    try:
        db.execute("INSERT INTO custom_recommendations(id, profile_id, title, url, why_it_fits, created_at) VALUES(?,?,?,?,?,?)",
                   (rid, profile_id, title, url, payload.why_it_fits.strip(), int(time.time())))
        db.commit()
    finally:
        db.close()
    return {"id": rid, "title": title, "url": url, "why_it_fits": payload.why_it_fits.strip()}


@router.delete("/api/dashboard/recommendations/{reco_key}")
def dismiss_recommendation(reco_key: str, request: Request):
    """custom_* recommendations (added via '+ Add') are actually deleted. Catalog/context recs
    are derived fresh from board_data every request, so removing one instead records it in
    dismissed_recommendations and the filter above excludes it going forward."""
    profile_id = require_coach_profile(request)
    db = _practice_db()
    try:
        if reco_key.startswith("custom_"):
            db.execute("DELETE FROM custom_recommendations WHERE id=? AND profile_id=?", (reco_key, profile_id))
        else:
            db.execute("INSERT OR IGNORE INTO dismissed_recommendations(profile_id, reco_key) VALUES(?,?)", (profile_id, reco_key))
        db.commit()
    finally:
        db.close()
    return {"dismissed": reco_key}


def _render_board_image_for(profile_id: str, call_id: str | None) -> bytes:
    """Shared by the cookie-gated user route and the bearer-key admin route — renders the same
    poster the Miro board used to, straight from board_data (or an admin override if set)."""
    override = admin_overrides.get_board_override(profile_id, call_id)
    if override and override.get("png"):
        return override["png"]
    if not (override and override.get("board_data")):
        cached_png = supabase_storage.download_board_png(profile_id=profile_id, call_id=call_id)
        if cached_png:
            return cached_png
    matched = _all_boards_for(profile_id, call_id=call_id) if call_id else []
    board_data = matched[0]["board_data"] if matched else _board_data_for(profile_id)
    if override and override.get("board_data"):
        board_data = override["board_data"]
    if not board_data or board_data.get("generation_mode") == "privacy_hold":
        raise HTTPException(404, "Your board isn't ready yet.")
    (title_text, character_text, affirmation_text, cards, ritual_text, gift_text, grounding_text,
     iam_lines, letting_go, mantra_text) = _poster_payload(board_data)
    try:
        png = board_poster.render_board_poster(
            title_text=title_text, character_text=character_text, affirmation_text=affirmation_text,
            cards=cards, ritual_text=ritual_text, gift_text=gift_text, grounding_text=grounding_text,
            iam_lines=iam_lines, letting_go=letting_go, mantra_text=mantra_text,
        )
    except Exception as exc:
        logger.warning("Dashboard board-image render failed: %s: %s", type(exc).__name__, str(exc)[:200])
        raise HTTPException(503, "Your board couldn't be rendered right now.") from exc
    supabase_storage.upload_board_png(png, profile_id=profile_id, call_id=call_id)
    return png


@router.get("/api/dashboard/board-image")
def dashboard_board_image(request: Request, call_id: str | None = None):
    profile_id = require_coach_profile(request)
    png = _render_board_image_for(profile_id, call_id)
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/api/admin/board-image/{profile_id}")
def admin_board_image(profile_id: str, request: Request, call_id: str | None = None):
    require_admin_key(request)
    png = _render_board_image_for(profile_id, call_id)
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})



def _practice_db():
    db_path = Path(__file__).resolve().parent / "data" / "manifest_state.db"
    db = sqlite3.connect(str(db_path))
    db.execute("CREATE TABLE IF NOT EXISTS custom_practices (id TEXT PRIMARY KEY, profile_id TEXT, title TEXT, duration TEXT, created_at INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS practice_checks (profile_id TEXT, item_id TEXT, checked INTEGER, PRIMARY KEY(profile_id, item_id))")
    db.execute("CREATE TABLE IF NOT EXISTS dismissed_recommendations (profile_id TEXT, reco_key TEXT, PRIMARY KEY(profile_id, reco_key))")
    db.execute("CREATE TABLE IF NOT EXISTS dismissed_practice_items (profile_id TEXT, item_id TEXT, PRIMARY KEY(profile_id, item_id))")
    db.execute("CREATE TABLE IF NOT EXISTS custom_recommendations (id TEXT PRIMARY KEY, profile_id TEXT, title TEXT, url TEXT, why_it_fits TEXT, created_at INTEGER)")
    db.commit()
    return db


def _reco_key(item: dict) -> str:
    """Recommendations are derived fresh from board_data every request (no DB id of their own —
    see recommendations.py), so dismissal is tracked by a stable hash of title+url rather than a
    stored row id, and applied as a filter on every /api/dashboard/me response."""
    raw = (item.get("title") or "") + "|" + (item.get("url") or "")
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _merged_daily_practice(profile_id: str, board_data: dict) -> list[dict]:
    items = list(daily_practice(board_data))
    db = _practice_db()
    try:
        for pid, title, dur in db.execute("SELECT id, title, duration FROM custom_practices WHERE profile_id=? ORDER BY created_at ASC", (profile_id,)).fetchall():
            items.append({"id": pid, "kind": "custom", "title": title, "detail": dur})
        checks = dict(db.execute("SELECT item_id, checked FROM practice_checks WHERE profile_id=?", (profile_id,)).fetchall())
        dismissed = {row[0] for row in db.execute("SELECT item_id FROM dismissed_practice_items WHERE profile_id=?", (profile_id,)).fetchall()}
    finally:
        db.close()
    items = [it for it in items if it["id"] not in dismissed]
    for it in items:
        it["checked"] = bool(checks.get(it["id"], False))
    return items


@router.post("/api/dashboard/practice")
async def add_custom_practice(request: Request):
    profile_id = require_coach_profile(request)
    body = await request.json()
    title = (body.get("title") or "").strip()[:140]
    duration = (body.get("duration") or "5 min").strip()[:24]
    if not title:
        raise HTTPException(400, "Practice title is required.")
    import uuid, time
    pid = "custom_" + uuid.uuid4().hex[:10]
    db = _practice_db()
    try:
        db.execute("INSERT INTO custom_practices(id, profile_id, title, duration, created_at) VALUES(?,?,?,?,?)",
                   (pid, profile_id, title, duration, int(time.time())))
        db.commit()
    finally:
        db.close()
    return {"id": pid, "title": title, "duration": duration, "checked": False}


@router.post("/api/dashboard/practice/toggle")
async def toggle_practice(request: Request):
    profile_id = require_coach_profile(request)
    body = await request.json()
    item_id = (body.get("id") or "").strip()
    checked = 1 if body.get("checked") else 0
    if not item_id:
        raise HTTPException(400, "Practice id is required.")
    db = _practice_db()
    try:
        db.execute("INSERT OR REPLACE INTO practice_checks(profile_id, item_id, checked) VALUES(?,?,?)",
                   (profile_id, item_id, checked))
        db.commit()
    finally:
        db.close()
    return {"id": item_id, "checked": bool(checked)}


@router.delete("/api/dashboard/practice/{item_id}")
def delete_practice_item(item_id: str, request: Request):
    """custom_* items (added via '+ Add') are actually deleted from custom_practices. Built-in
    daily_practice() items are derived fresh from board_data every request (no DB row of their
    own), so removing one instead records it in dismissed_practice_items and _merged_daily_practice
    filters it out going forward — same pattern as dismissed_recommendations."""
    profile_id = require_coach_profile(request)
    db = _practice_db()
    try:
        if item_id.startswith("custom_"):
            cur = db.execute("DELETE FROM custom_practices WHERE id=? AND profile_id=?", (item_id, profile_id))
            db.execute("DELETE FROM practice_checks WHERE item_id=? AND profile_id=?", (item_id, profile_id))
            db.commit()
            if cur.rowcount == 0:
                raise HTTPException(404, "Practice not found.")
        else:
            db.execute("INSERT OR IGNORE INTO dismissed_practice_items(profile_id, item_id) VALUES(?,?)", (profile_id, item_id))
            db.commit()
    finally:
        db.close()
    return {"deleted": item_id}


@router.post("/api/dashboard/logout")
def dashboard_logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        revoke_dashboard_token(token)
    response.delete_cookie(COOKIE)
    return {"logged_out": True}


@router.post("/api/dashboard/chat")
def dashboard_chat(payload: ChatMessage, request: Request):
    profile_id = require_coach_profile(request)
    client_ip = request.client.host if request.client else "unknown"
    if rate_limits.chat_limited(profile_id, client_ip):
        raise HTTPException(429, "You've reached the hourly limit for debrief chat. Please try again later.")
    profile = load_user_memory(profile_id)
    board_data = _board_data_for(profile_id)
    if not gemini_fallback.get_gemini_api_keys():
        raise HTTPException(503, "The debrief chat is unavailable right now. Please try again later.")

    system_instruction = "\n".join(prompts.build_context_parts(
        user_name=profile.get("user_name"),
        questionnaire=profile.get("questionnaire"),
        previous_summary=profile.get("summary"),
        board_data=board_data,
        debrief=True,
    ))
    contents = [
        types.Content(role="user" if turn.get("role") == "user" else "model",
                      parts=[types.Part(text=str(turn.get("text", ""))[:2000])])
        for turn in payload.history[-20:]
        if turn.get("text")
    ]
    contents.append(types.Content(role="user", parts=[types.Part(text=payload.message.strip())]))

    def _call(api_key: str, model: str) -> str:
        from google import genai
        with genai.Client(api_key=api_key) as client:
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=types.GenerateContentConfig(system_instruction=system_instruction, max_output_tokens=500),
            )
        return (response.text or "").strip()

    try:
        reply, _meta = gemini_fallback.run_with_gemini_fallback("text", _call, max_retries_per_model=1)
    except Exception as exc:
        logger.warning("Dashboard chat generation failed: %s", type(exc).__name__)
        raise HTTPException(502, "Hero couldn't respond just now. Please try again.") from exc
    if not reply:
        raise HTTPException(502, "Hero couldn't respond just now. Please try again.")
    return {"reply": reply}


# --- Admin API: bearer-key-protected endpoints for the separate Admin Dashboard app to actually
# edit a user's board/practice/recommendations, replacing the previous "admin can only impersonate
# the user's own dashboard controls, and can't touch the board at all" situation. ---

def require_admin_key(request: Request) -> None:
    import hmac
    expected = os.environ.get("MANIFEST_ADMIN_API_KEY", "")
    header = request.headers.get("authorization", "")
    given = header[7:] if header.lower().startswith("bearer ") else ""
    if not expected or not given or not hmac.compare_digest(expected.encode(), given.encode()):
        raise HTTPException(401, "Invalid or missing admin API key.")


@router.get("/api/admin/resolve/{call_id}")
def admin_resolve_profile(call_id: str, request: Request):
    """The Admin Dashboard app only knows a user by email + the voice call's UUID (call_id) —
    Manifest_Agent's real profile_id is "visit_" + sha256(browser cookie token), a different ID
    space entirely (the email-as-profile_id fallback in server.py only applies when no browser
    cookie exists at all, which real hero-flow sessions always have). So every other admin
    endpoint must be called with the profile_id this resolves, not the participant's email."""
    require_admin_key(request)
    import sqlite3
    db = sqlite3.connect(os.environ["MANIFEST_STATE_DB"])
    try:
        row = db.execute("SELECT profile_id FROM board_jobs WHERE call_id=? LIMIT 1", (call_id,)).fetchone()
    finally:
        db.close()
    if not row:
        raise HTTPException(404, "No board job found for this call_id.")
    return {"profile_id": row[0], "call_id": call_id}


class AdminBoardOverride(BaseModel):
    call_id: str | None = None
    png_base64: str | None = Field(default=None, max_length=8_000_000)
    board_data: dict | None = None


@router.put("/api/admin/board/{profile_id}")
def admin_set_board(profile_id: str, payload: AdminBoardOverride, request: Request):
    require_admin_key(request)
    if not payload.png_base64 and payload.board_data is None:
        raise HTTPException(400, "Provide png_base64 and/or board_data to override.")
    import base64
    png = base64.b64decode(payload.png_base64) if payload.png_base64 else None
    admin_overrides.set_board_override(profile_id, payload.call_id, png=png, board_data=payload.board_data)
    log_dashboard_access(profile_id, call_id=payload.call_id, source="admin_board_edit",
                          ip=request.client.host if request.client else None)
    return {"ok": True, "profile_id": profile_id, "call_id": payload.call_id}


@router.delete("/api/admin/board/{profile_id}")
def admin_clear_board(profile_id: str, request: Request, call_id: str | None = None):
    require_admin_key(request)
    admin_overrides.clear_board_override(profile_id, call_id)
    log_dashboard_access(profile_id, call_id=call_id, source="admin_board_clear",
                          ip=request.client.host if request.client else None)
    return {"ok": True}


class AdminPractice(BaseModel):
    title: str = Field(max_length=140)
    duration: str = Field(default="5 min", max_length=24)


@router.post("/api/admin/practice/{profile_id}")
def admin_add_practice(profile_id: str, payload: AdminPractice, request: Request):
    require_admin_key(request)
    title = payload.title.strip()
    if not title:
        raise HTTPException(400, "Practice title is required.")
    import uuid, time
    pid = "custom_" + uuid.uuid4().hex[:10]
    db = _practice_db()
    try:
        db.execute("INSERT INTO custom_practices(id, profile_id, title, duration, created_at) VALUES(?,?,?,?,?)",
                   (pid, profile_id, title, payload.duration.strip(), int(time.time())))
        db.commit()
    finally:
        db.close()
    log_dashboard_access(profile_id, source="admin_practice_add", ip=request.client.host if request.client else None)
    return {"id": pid, "title": title, "duration": payload.duration.strip(), "checked": False}


@router.delete("/api/admin/practice/{profile_id}/{item_id}")
def admin_delete_practice(profile_id: str, item_id: str, request: Request):
    require_admin_key(request)
    db = _practice_db()
    try:
        if item_id.startswith("custom_"):
            db.execute("DELETE FROM custom_practices WHERE id=? AND profile_id=?", (item_id, profile_id))
        else:
            db.execute("INSERT OR IGNORE INTO dismissed_practice_items(profile_id, item_id) VALUES(?,?)",
                       (profile_id, item_id))
        db.commit()
    finally:
        db.close()
    log_dashboard_access(profile_id, source="admin_practice_delete", ip=request.client.host if request.client else None)
    return {"deleted": item_id}


@router.post("/api/admin/recommendations/{profile_id}")
def admin_add_recommendation(profile_id: str, payload: CustomRecommendation, request: Request):
    require_admin_key(request)
    title = payload.title.strip()
    url = payload.url.strip()
    if not title or not url:
        raise HTTPException(400, "Title and link are required.")
    import uuid, time
    rid = "custom_" + uuid.uuid4().hex[:10]
    db = _practice_db()
    try:
        db.execute("INSERT INTO custom_recommendations(id, profile_id, title, url, why_it_fits, created_at) VALUES(?,?,?,?,?,?)",
                   (rid, profile_id, title, url, payload.why_it_fits.strip(), int(time.time())))
        db.commit()
    finally:
        db.close()
    log_dashboard_access(profile_id, source="admin_recommendation_add", ip=request.client.host if request.client else None)
    return {"id": rid, "title": title, "url": url, "why_it_fits": payload.why_it_fits.strip()}


@router.delete("/api/admin/recommendations/{profile_id}/{reco_key}")
def admin_delete_recommendation(profile_id: str, reco_key: str, request: Request):
    require_admin_key(request)
    db = _practice_db()
    try:
        if reco_key.startswith("custom_"):
            db.execute("DELETE FROM custom_recommendations WHERE id=? AND profile_id=?", (reco_key, profile_id))
        else:
            db.execute("INSERT OR IGNORE INTO dismissed_recommendations(profile_id, reco_key) VALUES(?,?)",
                       (profile_id, reco_key))
        db.commit()
    finally:
        db.close()
    log_dashboard_access(profile_id, source="admin_recommendation_delete", ip=request.client.host if request.client else None)
    return {"dismissed": reco_key}


@router.get("/api/admin/dashboard-data/{profile_id}")
def admin_dashboard_data(profile_id: str, request: Request, call_id: str | None = None):
    """Read-only snapshot the admin UI loads before editing — this is what lets the Admin Edit
    panel show *current* state (existing affirmation, existing practice/recommendation items,
    whether the board image is already overridden) instead of a blind "add" form with no context.
    board_data/recommendations reflect any existing override already applied, same as the user
    would see on their own dashboard."""
    require_admin_key(request)
    raw_board_data = _board_data_for(profile_id) if not call_id else next(
        (b["board_data"] for b in _all_boards_for(profile_id, call_id=call_id)), {}
    )
    board_data = _apply_board_override(profile_id, call_id, raw_board_data)
    override = admin_overrides.get_board_override(profile_id, call_id)
    return {
        "profile_id": profile_id,
        "board_data": {**board_data, "recommendations": _visible_recommendations(profile_id, board_data)},
        "daily_practice": _merged_daily_practice(profile_id, board_data),
        "has_affirmation_override": bool(override and override.get("board_data")),
        "has_image_override": bool(override and override.get("png")),
        "boards": [{"call_id": b["call_id"], "character_name": b["board_data"].get("character_name", "")}
                   for b in _all_boards_for(profile_id)],
    }


# --- Brevo API proxy: Vercel's outbound IP changes dynamically and Brevo's authorised-IP
# allowlist can't be disabled, so the dashboard's outreach tick/sync-stats routes call Brevo
# through this VPS (one static IP) instead of hitting api.brevo.com directly. ---

BREVO_API_ROOT = "https://api.brevo.com"


def require_cron_or_admin_key(request: Request) -> None:
    import hmac
    header = request.headers.get("authorization", "")
    given = header[7:] if header.lower().startswith("bearer ") else ""
    for env_var in ("CRON_SECRET", "MANIFEST_ADMIN_API_KEY"):
        expected = os.environ.get(env_var, "")
        if expected and given and hmac.compare_digest(expected.encode(), given.encode()):
            return
    raise HTTPException(401, "Invalid or missing bearer token.")


@router.api_route("/api/brevo-proxy/{path:path}", methods=["GET", "POST"])
def brevo_proxy(path: str, request: Request, body: dict | None = None):
    require_cron_or_admin_key(request)
    api_key = os.environ.get("BREVO_API_KEY", "")
    if not api_key:
        raise HTTPException(503, "BREVO_API_KEY not configured on this server.")
    headers = {"accept": "application/json", "api-key": api_key}
    url = f"{BREVO_API_ROOT}/{path}"
    if request.method == "GET":
        response = requests.get(url, headers=headers, params=dict(request.query_params), timeout=20)
    else:
        headers["content-type"] = "application/json"
        response = requests.post(url, headers=headers, json=body or {}, timeout=20)
    return Response(content=response.content, status_code=response.status_code,
                     media_type=response.headers.get("content-type", "application/json"))
