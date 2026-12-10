"""Photographic asset providers behind one validated response contract."""

from base64 import b64decode
from io import BytesIO
import os
from typing import Callable

from PIL import Image
import requests

MAX_IMAGE_BYTES = 6_000_000
ImageProvider = Callable[[str, str], tuple[bytes, str]]


def validate_asset(data: bytes, mime: str) -> tuple[bytes, str]:
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Image is empty or exceeds the upload limit")
    with Image.open(BytesIO(data)) as image:
        expected = {"JPEG": "image/jpeg", "PNG": "image/png"}.get(image.format)
        if expected != mime or min(image.size) < 256 or image.width * image.height > 16_000_000:
            raise ValueError("Image format or dimensions are not supported")
        image.verify()
    return data, mime


def generate_gpt_image(prompt: str, aspect_ratio: str) -> tuple[bytes, str]:
    response = requests.post(
        "https://api.openai.com/v1/images/generations",
        headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]},
        json={
            "model": os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1.5"),
            "prompt": prompt, "size": "1536x1024" if aspect_ratio == "3:2" else "1024x1024",
            "quality": "medium", "output_format": "jpeg", "n": 1,
        },
        timeout=(5, 55), allow_redirects=False,
    )
    response.raise_for_status()
    return validate_asset(b64decode(response.json()["data"][0]["b64_json"], validate=True), "image/jpeg")


def generate_asset(prompt: str, aspect_ratio: str, gemini: ImageProvider | None) -> tuple[bytes, str]:
    if os.getenv("OPENAI_API_KEY"):
        try:
            return generate_gpt_image(prompt, aspect_ratio)
        except (requests.RequestException, ValueError, OSError, KeyError, IndexError, TypeError):
            if gemini is None:
                raise
    if gemini is None:
        raise ValueError("No photographic image provider is configured")
    return gemini(prompt, aspect_ratio)


def plan_creative_board_with_openai(
    board_data: dict,
    *,
    api_key: str | None = None,
    model: str | None = None,
) -> dict:
    """Enrich validated factual board_data with structured creative direction via OpenAI Responses API."""
    import json
    import logging
    logger = logging.getLogger(__name__)
    if not isinstance(board_data, dict) or board_data.get("generation_mode") == "privacy_hold":
        return board_data
    key = (api_key if api_key is not None else os.getenv("OPENAI_API_KEY", "")).strip()
    if not key:
        return board_data
    board_model = (model or os.getenv("OPENAI_BOARD_MODEL", "gpt-4.1-mini")).strip() or "gpt-4.1-mini"
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "character_name": {"type": "string"},
            "affirmation": {"type": "string"},
            "movie_scene": {"type": "string"},
            "grounding_story": {"type": "string"},
        },
        "required": ["character_name", "affirmation", "movie_scene", "grounding_story"],
    }
    editorial = board_data.get("editorial") or {}
    rejected = list(editorial.get("rejected_preferences") or [])
    ritual = editorial.get("ritual")
    if isinstance(ritual, str) and any(
        term in ritual.lower() and any(term in r.lower() for r in rejected)
        for term in ("writ", "journal")
    ):
        ritual = ""
    safe_context = {
        "user_name": board_data.get("user_name", ""),
        "facets": board_data.get("facets") or {},
        "editorial": {
            k: v for k, v in {
                "ritual": ritual,
                "gift": editorial.get("gift"),
                "strengths": editorial.get("strengths"),
                "builder_dreamer": editorial.get("builder_dreamer"),
                "first_step": editorial.get("first_step"),
                "rejected_preferences": rejected,
            }.items() if v
        },
    }
    try:
        resp = requests.post(
            "https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "model": board_model,
                "input": [
                    {
                        "role": "system",
                        "content": (
                            "Create a deeply personal, emotionally resonant 2027 vision board in the user's own first-person voice ('I') "
                            "from the provided factual context only. Write rich, vivid, story-driven cards (3-5 sentences per card) that feel "
                            "like a quiet mirror of who they are becoming—never a generic motivational poster: "
                            "1. Who I Am Becoming in 2027: Reflect their authentic future identity (using their chosen name/title) and how their real-life strengths carry into 2027. "
                            "2. My 2027 Scene: Paint a sensory, everyday moment from their 2027 life using their exact words, people, and feelings. "
                            "3. My Proof (What's Already Real): Anchor their confidence in real moments of pride, joy, bliss, or freedom they shared from 2026. "
                            "4. Bringing 2027 Into Today: Show how they pull 2027 into the present through their concrete action—reflecting Time Compression, Character Economics, "
                            "and the Builder and Dreamer inside them in warm, ordinary language (never naming Ethos, Flowing Indian, Qubit, or Converse AI). "
                            "5. Include only the supported facets (Support, Ritual, Gift of 2026, Friction) that the user actually shared; omit any unsupported section, "
                            "never invent missing facts, and never present rejected_preferences as current or future practices."
                        ),
                    },
                    {"role": "user", "content": json.dumps(safe_context, ensure_ascii=False)},
                ],
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": "manifest_creative_board",
                        "strict": True,
                        "schema": schema,
                    }
                },
            },
            timeout=12,
        )
        if resp.status_code == 429:
            logger.warning("OpenAI Responses quota/billing limit reached (HTTP 429); trying Gemini fallback")
            return _plan_creative_board_with_gemini(board_data, safe_context, logger)
        resp.raise_for_status()
        payload = resp.json()
        raw_text = payload.get("output_text") or ""
        if not raw_text:
            for item in payload.get("output") or []:
                for part in item.get("content") or []:
                    if part.get("type") == "output_text" and part.get("text"):
                        raw_text = part["text"]
                        break
                if raw_text:
                    break
        creative = json.loads(raw_text) if raw_text else {}
        if not isinstance(creative, dict):
            return board_data
        updated = dict(board_data)
        for field in ("character_name", "affirmation", "movie_scene", "grounding_story"):
            val = creative.get(field)
            if isinstance(val, str) and val.strip():
                updated[field] = val.strip()
        updated["creative_provider"] = "openai_responses"
        return updated
    except Exception as exc:
        logger.warning("OpenAI Responses creative planning skipped (%s); trying Gemini fallback", type(exc).__name__)
        return _plan_creative_board_with_gemini(board_data, safe_context, logger)


def _plan_creative_board_with_gemini(board_data: dict, safe_context: dict, logger) -> dict:
    """Fallback creative board planning via Gemini Generate Content API when OpenAI is unavailable."""
    import json
    if os.getenv("BOARD_FALLBACK_ENABLED", "true").strip().lower() == "false":
        return board_data
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return board_data
    text_model = os.getenv("GEMINI_TEXT_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
    try:
        from google import genai
        from google.genai import types
        with genai.Client(api_key=gemini_key, http_options={"api_version": "v1beta"}) as client:
            resp = client.models.generate_content(
                model=text_model,
                contents=(
                    "Create personalized, grounded 2027 vision board creative direction from the provided "
                    "factual context only. Do not invent personal facts. Return JSON with keys: "
                    "character_name, affirmation, movie_scene, grounding_story.\n"
                    + json.dumps(safe_context, ensure_ascii=False)
                ),
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            )
        creative = json.loads(resp.text or "{}")
        if not isinstance(creative, dict):
            return board_data
        updated = dict(board_data)
        for field in ("character_name", "affirmation", "movie_scene", "grounding_story"):
            val = creative.get(field)
            if isinstance(val, str) and val.strip():
                updated[field] = val.strip()
        updated["creative_provider"] = "gemini_fallback"
        return updated
    except Exception as exc:
        logger.warning("Gemini creative board fallback skipped: %s", type(exc).__name__)
        return board_data
