"""
Lightweight persistent user profile, questionnaire, transcript, and board store
for Hero (Manifest 2027). Keyed by email (with fallback to user_name) so every
user's context, memory, and Manifestation Board stay isolated.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from google import genai

SESSIONS_DIR = Path(__file__).resolve().parent / "sessions"
SESSIONS_DIR.mkdir(exist_ok=True)


def _safe_user_key(user_id: Optional[str]) -> str:
    raw = (user_id or "guest").strip().lower()
    cleaned = re.sub(r"[^a-z0-9_.-]+", "_", raw).strip("_.")
    return cleaned or "guest"


def _profile_path(user_id: Optional[str]) -> Path:
    return SESSIONS_DIR / f"{_safe_user_key(user_id)}.json"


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
        data = json.loads(path.read_text(encoding="utf-8"))
        data.setdefault("email", "")
        data.setdefault("user_name", "Guest")
        data.setdefault("questionnaire", {})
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
) -> Dict[str, Any]:
    """Save or update a user's email, name, and pre-call questionnaire."""
    data = load_user_memory(email)
    data["email"] = email.strip().lower()
    if user_name and user_name.strip():
        data["user_name"] = user_name.strip()
    data["questionnaire"] = questionnaire or {}
    data["updated_at"] = datetime.now(timezone.utc).isoformat()
    _profile_path(email).write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return data


def save_board_result(
    user_id: Optional[str],
    board_data: Dict[str, Any],
    miro_board_url: Optional[str],
) -> Dict[str, Any]:
    """Persist extracted 6-facet board JSON and Miro board URL for the user."""
    data = load_user_memory(user_id)
    data["board_data"] = board_data
    if miro_board_url:
        data["miro_board_url"] = miro_board_url
    data["board_updated_at"] = datetime.now(timezone.utc).isoformat()
    _profile_path(user_id).write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return data


def save_session_and_summarize(
    api_key: str,
    user_id: Optional[str],
    transcript: List[Dict[str, str]],
    user_name: Optional[str] = None,
) -> Optional[str]:
    """Persist the call transcript and update the user's cross-session memory summary."""
    if not transcript or len(transcript) < 2:
        return None

    data = load_user_memory(user_id)
    if user_name and user_name.strip():
        data["user_name"] = user_name.strip()
    data["sessions"].append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "transcript": transcript,
    })
    data["sessions"] = data["sessions"][-10:]

    convo_text = "\n".join(
        f"{'User' if t.get('role') == 'user' else 'Hero'}: {t.get('text', '')}"
        for t in transcript
        if t.get("text")
    )

    summary = data.get("summary", "")
    if api_key and convo_text.strip():
        try:
            client = genai.Client(api_key=api_key)
            prompt = (
                "Summarize this Manifest 2027 voice call in 4-6 concise bullet points so Hero "
                "remembers this person on their next call. Include (only if shared): their name, "
                "their 2026 real proof story, their 2027 movie scene, their future identity/nickname, "
                "and any key friction/time/people context. Keep it warm and factual.\n\n"
                f"Previous memory:\n{summary or 'None'}\n\n"
                f"Latest call:\n{convo_text}"
            )
            resp = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=prompt,
            )
            if getattr(resp, "text", None):
                summary = resp.text.strip()
                data["summary"] = summary
        except Exception:
            pass

    _profile_path(user_id).write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary
