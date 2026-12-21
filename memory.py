"""
Lightweight persistent user profile, questionnaire, transcript, and board store
for Hero (Manifest 2027). Keyed by email (with fallback to user_name) so every
user's context, memory, and Manifestation Board stay isolated.
"""
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from typing import Any, Dict, List, Optional

from google import genai

from questionnaire import usable_questionnaire
from conversation_context import conversation_context

profile_lock = RLock()


def _safe_user_key(user_id: Optional[str]) -> str:
    raw = (user_id or "guest").strip().lower()
    cleaned = re.sub(r"[^a-z0-9_.-]+", "_", raw).strip("_.")
    return cleaned or "guest"


def _profile_path(user_id: Optional[str]) -> Path:
    directory = Path(os.getenv("MANIFEST_PROFILE_DIR") or SESSIONS_DIR)
    return directory / f"{_safe_user_key(user_id)}.json"


SESSIONS_DIR = Path(__file__).resolve().parent / "sessions"


def _write_profile(user_id: Optional[str], data: Dict[str, Any]) -> None:
    path = _profile_path(user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            json.dump(data, temp, indent=2, ensure_ascii=False)
            temp.close()
            temp_path.replace(path)
        finally:
            temp.close()
            temp_path.unlink(missing_ok=True)


def load_user_memory(user_id: Optional[str]) -> Dict[str, Any]:
    """Load full user profile by email (or fallback user_name)."""
    path = _profile_path(user_id)
    if not path.exists():
        return {
            "email": user_id if (user_id and "@" in user_id) else "",
            "user_name": "" if (user_id and "@" in user_id) else (user_id or "Guest"),
            "questionnaire": {},
            "summary": "",
            "sessions": [],
            "board_data": None,
            "miro_board_url": None,
        }
    try:
        with profile_lock:
            data = json.loads(path.read_text(encoding="utf-8"))
        data.setdefault("email", "")
        data.setdefault("user_name", "Guest")
        data["questionnaire"] = usable_questionnaire(data.get("questionnaire"))
        data.setdefault("summary", "")
        data.setdefault("sessions", [])
        data.setdefault("board_data", None)
        data.setdefault("miro_board_url", None)
        return data
    except Exception:
        return {
            "email": "",
            "user_name": user_id or "Guest",
            "questionnaire": {},
            "summary": "",
            "sessions": [],
            "board_data": None,
            "miro_board_url": None,
        }


def save_onboarding_profile(
    email: str,
    user_name: str,
    questionnaire: Dict[str, Any],
    profile_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Save or update a user's email, name, and pre-call questionnaire."""
    key = profile_id or email
    with profile_lock:
        data = load_user_memory(key)
        if profile_id and not data.get("journey_started") and not data.get("email"):
            data["user_name"] = ""
        if email.strip():
            data["email"] = email.strip().lower()
        if user_name and user_name.strip():
            data["user_name"] = user_name.strip()
        data["questionnaire"] = usable_questionnaire({**data["questionnaire"], **questionnaire})
        if profile_id:
            data["journey_started"] = True
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_profile(key, data)
    return data


def save_journey_note(profile_id: str, prompt: str, transcript: str, *, typed: bool = False,
                       skipped: bool = False) -> dict:
    with profile_lock:
        profile = load_user_memory(profile_id)
        profile.setdefault("journey_notes", {})[prompt] = bool(transcript)
        if skipped:
            # journey_notes[prompt] stays False for a skip (transcript is ""), same as it always
            # has been — this sibling dict is the only thing that distinguishes "explicitly
            # skipped" from "never reached" for the dashboard funnel-tracking payload.
            profile.setdefault("journey_skipped", {})[prompt] = True
        typed_notes = profile.setdefault("journey_typed", {})
        if typed:
            typed_notes[prompt] = True
        else:
            typed_notes.pop(prompt, None)
        if prompt == "name":
            profile["user_name"] = transcript
        elif transcript:
            profile["questionnaire"][prompt] = transcript
        else:
            profile["questionnaire"].pop(prompt, None)
        _write_profile(profile_id, profile)
    return profile


def save_journey_skip_remaining(profile_id: str, prompts: set[str]) -> dict:
    """Marks every prompt in `prompts` that hasn't already been answered/skipped as skipped,
    in a single lock acquisition — so 'Skip to email' can't leave the journey half-skipped if
    interrupted mid-way, unlike calling save_journey_note once per prompt."""
    with profile_lock:
        profile = load_user_memory(profile_id)
        notes = profile.setdefault("journey_notes", {})
        skipped_map = profile.setdefault("journey_skipped", {})
        typed_notes = profile.setdefault("journey_typed", {})
        for prompt in prompts:
            if notes.get(prompt):
                continue
            notes[prompt] = False
            skipped_map[prompt] = True
            typed_notes.pop(prompt, None)
            profile["questionnaire"].pop(prompt, None)
        _write_profile(profile_id, profile)
    return profile


def save_lead_id(profile_id: str, lead_id: str) -> dict:
    """Mints-once the Brevo outreach lead id a profile arrived with (from a ?lead= URL param),
    so every later dashboard capture() call for this profile can carry it and link the
    eventual agent_sessions row straight to its outreach_leads row."""
    with profile_lock:
        profile = load_user_memory(profile_id)
        profile.setdefault("lead_id", lead_id)
        _write_profile(profile_id, profile)
    return profile


def save_journey_call_id(profile_id: str, call_id: str) -> dict:
    """Mints-once the voice call_id that the journey entry/questionnaire capture events use, so
    the eventual /ws/voice session lands on the exact same agent_sessions row (same external_id)
    on the admin dashboard instead of creating a second, disconnected session."""
    with profile_lock:
        profile = load_user_memory(profile_id)
        profile.setdefault("journey_call_id", call_id)
        _write_profile(profile_id, profile)
    return profile


def save_board_result(
    user_id: Optional[str],
    board_data: Dict[str, Any],
    miro_board_url: Optional[str],
    miro_images_added: Optional[List[str]] = None,
    fingerprint: Optional[str] = None,
    miro_image_errors: Optional[List[str]] = None,
    miro_illustrated_images: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Persist extracted 6-facet board JSON and Miro board URL for the user."""
    with profile_lock:
        data = load_user_memory(user_id)
        data["board_data"] = board_data
        data["miro_board_url"] = miro_board_url
        data["miro_images_added"] = miro_images_added
        data["miro_image_errors"] = miro_image_errors
        data["miro_illustrated_images"] = miro_illustrated_images
        data["board_fingerprint"] = fingerprint
        data["board_updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_profile(user_id, data)
    return data


def save_voice_progress(profile_id: str, call_id: str, attempt: int, transcript: list[dict], *, completed: bool = False) -> None:
    with profile_lock:
        profile = load_user_memory(profile_id)
        progress = profile.setdefault("voice_progress", {})
        previous = progress.get(call_id, {})
        if previous.get("completed") or previous.get("attempt", 0) > attempt:
            return
        progress[call_id] = {
            "attempt": attempt,
            "completed": completed,
            "transcript": transcript if completed else transcript[-60:],
            "context": conversation_context(profile.get("journey_notes", {}), transcript, completed=completed),
        }
        profile["voice_progress"] = dict(list(progress.items())[-5:])
        _write_profile(profile_id, profile)


def get_or_start_voice_clock(profile_id: str, call_id: str, duration: int, wrap_window: int) -> dict:
    with profile_lock:
        profile = load_user_memory(profile_id)
        clocks = profile.setdefault("voice_clocks", {})
        if call_id in clocks:
            return clocks[call_id]
        deadline = time.time() + duration
        clock = {"deadline": deadline, "wrap_at": deadline - wrap_window, "wrap_claimed": False}
        clocks[call_id] = clock
        # Retain every unexpired clock so starting another call cannot extend an existing deadline.
        recent = sorted(clocks, key=lambda key: clocks[key]["deadline"], reverse=True)
        keep = set(recent[:32])
        profile["voice_clocks"] = {key: value for key, value in clocks.items()
                                   if key in keep or value["deadline"] >= time.time() - 86400}
        _write_profile(profile_id, profile)
        return clock


def claim_voice_wrap(profile_id: str, call_id: str) -> bool:
    with profile_lock:
        profile = load_user_memory(profile_id)
        clock = profile.get("voice_clocks", {}).get(call_id)
        if not clock or clock["wrap_claimed"] or not clock["wrap_at"] <= time.time() < clock["deadline"]:
            return False
        clock["wrap_claimed"] = True
        _write_profile(profile_id, profile)
        return True


def save_session_and_summarize(
    api_key: str,
    user_id: Optional[str],
    transcript: List[Dict[str, str]],
    user_name: Optional[str] = None,
    *,
    call_id: Optional[str] = None,
    attempt: int = 1,
) -> Optional[str]:
    """Persist the call transcript and update the user's cross-session memory summary."""
    if not transcript or len(transcript) < 2:
        return None

    with profile_lock:
        data = load_user_memory(user_id)
        if user_name and user_name.strip():
            data["user_name"] = user_name.strip()
        sessions = data["sessions"]
        session = {"timestamp": datetime.now(timezone.utc).isoformat(), "transcript": transcript}
        if call_id is not None:
            session.update(call_id=call_id, attempt=attempt)
        existing_index = next(
            (index for index, saved in enumerate(sessions) if call_id is not None and saved.get("call_id") == call_id),
            None,
        )
        if existing_index is None:
            data["sessions"] = [*sessions, session][-10:]
        else:
            existing = sessions[existing_index]
            if existing.get("attempt", 1) >= attempt:
                return data.get("summary")
            session["timestamp"] = existing["timestamp"]
            sessions[existing_index] = session
        _write_profile(user_id, data)

    convo_text = "\n".join(
        f"{'User' if t.get('role') == 'user' else 'Hero'}: {t.get('text', '')}"
        for t in transcript
        if t.get("text") and not t.get("interrupted")
    )

    summary = data.get("summary", "")
    if api_key and convo_text.strip():
        try:
            client = genai.Client(api_key=api_key)
            prompt = (
                "Summarize this Manifest 2027 voice call in 4-6 concise bullet points so Hero "
                "remembers this person on their next call. Include (only if shared): their name, "
                "their 2026 real proof story, their 2027 movie scene, their future identity/nickname, "
                "what they want to be proud of in 2027, and any key friction/time/people context. "
                "Preserve named feelings, their own insights, and requests or topics they declined "
                "when relevant. Keep it warm and factual.\n\n"
                f"Previous memory:\n{summary or 'None'}\n\n"
                f"Latest call:\n{convo_text}"
            )
            resp = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
            )
            if getattr(resp, "text", None):
                summary = resp.text.strip()
                with profile_lock:
                    latest = load_user_memory(user_id)
                    if latest["sessions"] and latest["sessions"][-1] == session:
                        latest["summary"] = summary
                        _write_profile(user_id, latest)
        except Exception:
            pass

    return summary
