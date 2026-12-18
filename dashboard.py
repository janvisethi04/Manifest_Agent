import sqlite3
from pathlib import Path
"""Voice Coach dashboard: a per-user page reached via the post-call email's magic link, showing
the user's own vision board, recommendations, a daily practice checklist, and a text debrief chat
with Hero about their own board. Separate cookie/auth from journey.py's onboarding flow — see
dashboard_auth.py for why the two can't share journey.py's one-way-hash cookie scheme."""

import hashlib
import logging
import re

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from google.genai import types
from pydantic import BaseModel, Field

import board_jobs
import board_poster
import supabase_storage
from dashboard_auth import COOKIE, SESSION_TTL_SECONDS, accept_dashboard_token, issue_session_token, revoke_dashboard_token
from dashboard_capture import valid_email
import dashboard_otp
import gemini_fallback
from memory import load_user_memory
from miro_board import _poster_payload
import prompts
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


def _board_data_for(profile_id: str) -> dict:
    job = board_jobs.latest_for_profile(profile_id) if board_jobs.enabled() else None
    if job and job.get("board_data"):
        return job["board_data"]
    return load_user_memory(profile_id).get("board_data") or {}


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
                f"SELECT call_id, result FROM board_jobs WHERE profile_id IN ({placeholders}) AND call_id=? AND state='ready' ORDER BY rowid DESC",
                (*pids, call_id),
            ).fetchall()
        else:
            rows = db.execute(
                f"SELECT call_id, result FROM board_jobs WHERE profile_id IN ({placeholders}) AND state='ready' ORDER BY rowid DESC",
                tuple(pids),
            ).fetchall()
    finally:
        db.close()
    out = []
    for cid, res in rows:
        if not res:
            continue
        try:
            r = json.loads(res)
            bd = r.get("board_data") or r
            if isinstance(bd, dict) and bd.get("generation_mode") != "privacy_hold":
                out.append({"call_id": cid, "board_data": bd, "board_url": r.get("board_url") or bd.get("board_url") or ""})
        except Exception:
            pass
    return out


@router.get("/api/dashboard/me")
def dashboard_me(request: Request, response: Response, call_id: str | None = None):
    response.headers["Cache-Control"] = "no-store"
    profile_id = require_coach_profile(request)
    profile = load_user_memory(profile_id)
    board_data = _board_data_for(profile_id)
    if call_id:
        try:
            job = board_jobs.get_job(call_id)
            if job and job.get("profile_id") in _profile_ids_for_email(profile_id) and isinstance(job.get("board_data"), dict):
                board_data = job["board_data"]
        except Exception:
            pass
    recommendations = board_data.get("recommendations") or __import__("recommendations")._context_fallback_recs(board_data)
    db = _practice_db()
    try:
        dismissed = {row[0] for row in db.execute("SELECT reco_key FROM dismissed_recommendations WHERE profile_id=?", (profile_id,)).fetchall()}
        custom_rows = db.execute(
            "SELECT id, title, url, why_it_fits FROM custom_recommendations WHERE profile_id=? ORDER BY created_at ASC", (profile_id,)
        ).fetchall()
    finally:
        db.close()
    visible_recs = [{**item, "reco_key": _reco_key(item)} for item in recommendations if _reco_key(item) not in dismissed]
    visible_recs += [{"id": rid, "reco_key": rid, "title": title, "url": url, "why_it_fits": why} for rid, title, url, why in custom_rows]
    return {
        "user_name": profile.get("user_name", ""),
        "questionnaire": profile.get("questionnaire", {}),
        "board_data": {**board_data, "recommendations": visible_recs},
        "daily_practice": _merged_daily_practice(profile_id, board_data),
        "boards": [{"call_id": b["call_id"], "character_name": b["board_data"].get("character_name", ""), "board_url": b["board_url"]} for b in _all_boards_for(profile_id)],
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


@router.get("/api/dashboard/board-image")
def dashboard_board_image(request: Request, call_id: str | None = None):
    """Renders the same poster the Miro board uses, straight from board_data — so the dashboard
    shows the actual vision board inline instead of only linking out to Miro."""
    profile_id = require_coach_profile(request)
    matched = _all_boards_for(profile_id, call_id=call_id) if call_id else []
    board_data = matched[0]["board_data"] if matched else _board_data_for(profile_id)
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
        logger.warning("Dashboard board-image render failed: %s", type(exc).__name__)
        raise HTTPException(503, "Your board couldn't be rendered right now.") from exc
    supabase_storage.upload_board_png(png, profile_id=profile_id, call_id=call_id)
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
