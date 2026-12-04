"""
Manifestation Board extractor & Miro REST API v2 generator for Hero (Manifest 2027).
1. Extracts the 6 Facets + Character + Movie Scene + Grounding Evidence from
   [Pre-Call Questionnaire + Call Transcript] using gemini-3.5-flash-lite.
2. Creates a visual Miro board with styled frames & sticky notes via Miro REST API v2
   when MIRO_ACCESS_TOKEN is configured.
"""
import json
import logging
import os
from typing import Any, Dict, List, Optional

import requests
from google import genai
from google.genai import types

logger = logging.getLogger("hero-miro")

MIRO_API_BASE = "https://api.miro.com/v2"

FACET_LAYOUT = [
    ("meaning_and_horizon", "1. Meaning & Horizon", "light_yellow", -640, -260),
    ("people_and_authority", "2. People & Support", "light_blue", 0, -260),
    ("time_and_energy", "3. Time & Energy", "light_green", 640, -260),
    ("thinking_habits", "4. Thinking Habits", "light_pink", -640, 260),
    ("unknowns_and_edges", "5. Unknowns & Next Prototype", "violet", 0, 260),
    ("friction_and_reality", "6. Friction & Reality", "orange", 640, 260),
]


def extract_manifestation_board(
    api_key: str,
    profile: Dict[str, Any],
    transcript: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """Use gemini-3.5-flash-lite to synthesize questionnaire + transcript into 6-facet board JSON."""
    user_name = profile.get("user_name") or "Friend"
    questionnaire = profile.get("questionnaire") or {}

    if transcript is None:
        sessions = profile.get("sessions") or []
        transcript = sessions[-1].get("transcript", []) if sessions else []

    convo_text = "\n".join(
        f"{'User' if t.get('role') == 'user' else 'Hero'}: {t.get('text', '')}"
        for t in transcript
        if t.get("text")
    )

    fallback = {
        "user_name": user_name,
        "character_name": f"2027 {user_name}",
        "movie_scene": questionnaire.get("meaning_2027") or "Living 2027 with calm clarity.",
        "grounding_story": questionnaire.get("pride_2026") or "Resilience shown in 2026.",
        "facets": {
            "meaning_and_horizon": questionnaire.get("meaning_2027") or "Clarity and purpose in 2027.",
            "people_and_authority": questionnaire.get("people_support") or "Trusted people and collaborators.",
            "time_and_energy": questionnaire.get("time_energy") or "Peak focus windows from 2026.",
            "thinking_habits": questionnaire.get("thinking_style") or "Steady prototyping and testing.",
            "unknowns_and_edges": questionnaire.get("next_prototype") or "Next small prototype to unlock.",
            "friction_and_reality": questionnaire.get("friction_blocker") or "Old doubts being left behind.",
        },
    }

    if not api_key:
        return fallback

    prompt = (
        "You are the Manifest 2027 Board Printer. Synthesize the user's pre-call questionnaire and "
        "voice call transcript into a warm, deeply personal 6-facet Manifestation Board using the "
        "user's own words wherever possible.\n\n"
        "Return ONLY valid JSON with this exact schema:\n"
        "{\n"
        '  "user_name": "string",\n'
        '  "character_name": "string (the 2027 character name or nickname)",\n'
        '  "movie_scene": "string (1-2 sentences describing their 2027 scene)",\n'
        '  "grounding_story": "string (1-2 sentences of real 2026/past proof)",\n'
        '  "facets": {\n'
        '    "meaning_and_horizon": "string (1-2 sentences)",\n'
        '    "people_and_authority": "string (1-2 sentences)",\n'
        '    "time_and_energy": "string (1-2 sentences)",\n'
        '    "thinking_habits": "string (1-2 sentences)",\n'
        '    "unknowns_and_edges": "string (1-2 sentences)",\n'
        '    "friction_and_reality": "string (1-2 sentences)"\n'
        "  }\n"
        "}\n\n"
        f"User Name: {user_name}\n"
        f"Pre-Call Questionnaire:\n{json.dumps(questionnaire, indent=2, ensure_ascii=False)}\n\n"
        f"Call Transcript:\n{convo_text or 'No call transcript yet.'}"
    )

    try:
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
            ),
        )
        if getattr(resp, "text", None):
            parsed = json.loads(resp.text)
            if isinstance(parsed, dict) and isinstance(parsed.get("facets"), dict):
                return parsed
    except Exception as exc:
        logger.warning("Board extraction failed, using fallback: %s", exc)

    return fallback


def create_miro_board(
    miro_token: str,
    board_data: Dict[str, Any],
) -> Optional[str]:
    """Create a 6-facet Manifestation Board on Miro via REST API v2 and return its viewLink."""
    token = (miro_token or os.getenv("MIRO_ACCESS_TOKEN", "")).strip()
    if not token:
        return None

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    user_name = board_data.get("user_name") or "Friend"
    character_name = board_data.get("character_name") or f"2027 {user_name}"
    board_name = f"{user_name} — 2027 Manifestation Board"[:60]

    board_resp = requests.post(
        f"{MIRO_API_BASE}/boards",
        headers=headers,
        json={
            "name": board_name,
            "description": f"Manifest 2027 board for {user_name} ({character_name})",
        },
        timeout=20,
    )
    board_resp.raise_for_status()
    board_json = board_resp.json()
    board_id = board_json["id"]
    view_link = board_json.get("viewLink") or f"https://miro.com/app/board/{board_id}/"

    # Top Hero Projection & Grounding Banner Frame
    requests.post(
        f"{MIRO_API_BASE}/boards/{board_id}/frames",
        headers=headers,
        json={
            "data": {"title": f"✨ {user_name} as '{character_name}' — 2027 Vision", "format": "custom"},
            "geometry": {"width": 1820, "height": 260},
            "position": {"x": 0, "y": -640},
        },
        timeout=15,
    )

    banner_notes = [
        (f"🎬 2027 Movie Scene:\n{board_data.get('movie_scene', '')}", "light_blue", -460),
        (f"🪨 Grounding Proof:\n{board_data.get('grounding_story', '')}", "light_green", 460),
    ]
    for content, color, x_pos in banner_notes:
        requests.post(
            f"{MIRO_API_BASE}/boards/{board_id}/sticky_notes",
            headers=headers,
            json={
                "data": {"content": content[:2000], "shape": "rectangle"},
                "style": {"fillColor": color},
                "geometry": {"width": 780},
                "position": {"x": x_pos, "y": -640},
            },
            timeout=15,
        )

    # 6 Facet Frames + Sticky Notes
    facets = board_data.get("facets") or {}
    for key, title, color, x_pos, y_pos in FACET_LAYOUT:
        text = facets.get(key) or "To be explored further."
        requests.post(
            f"{MIRO_API_BASE}/boards/{board_id}/frames",
            headers=headers,
            json={
                "data": {"title": title, "format": "custom"},
                "geometry": {"width": 560, "height": 420},
                "position": {"x": x_pos, "y": y_pos},
            },
            timeout=15,
        )
        requests.post(
            f"{MIRO_API_BASE}/boards/{board_id}/sticky_notes",
            headers=headers,
            json={
                "data": {"content": text[:2000], "shape": "square"},
                "style": {"fillColor": color},
                "geometry": {"width": 440},
                "position": {"x": x_pos, "y": y_pos},
            },
            timeout=15,
        )

    return view_link
