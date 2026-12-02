"""
Lightweight persistent user memory & session transcript store for Hero (Manifest 2027).
Stores call transcripts and distills a warm, human summary (past proof, 2027 scene,
future identity, and 6-facet context) so Hero remembers the user across sessions.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from google import genai

SESSIONS_DIR = Path(__file__).resolve().parent / "sessions"
SESSIONS_DIR.mkdir(exist_ok=True)


def _safe_user_key(user_name: Optional[str]) -> str:
    raw = (user_name or "guest").strip().lower()
    cleaned = re.sub(r"[^a-z0-9_-]+", "_", raw).strip("_")
    return cleaned or "guest"


def load_user_memory(user_name: Optional[str]) -> Dict[str, Any]:
    path = SESSIONS_DIR / f"{_safe_user_key(user_name)}.json"
    if not path.exists():
        return {"user_name": user_name or "Guest", "summary": "", "sessions": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"user_name": user_name or "Guest", "summary": "", "sessions": []}


def save_session_and_summarize(
    api_key: str,
    user_name: Optional[str],
    transcript: List[Dict[str, str]],
) -> Optional[str]:
    """Persist the call transcript and update the user's cross-session memory summary."""
    if not transcript or len(transcript) < 2:
        return None

    key = _safe_user_key(user_name)
    path = SESSIONS_DIR / f"{key}.json"
    data = load_user_memory(user_name)
    data["user_name"] = user_name or data.get("user_name") or "Guest"
    data["sessions"].append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "transcript": transcript,
    })
    # Keep last 10 sessions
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

    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary
