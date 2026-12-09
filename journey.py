"""Private, browser-scoped reflection priming."""

import asyncio
import hashlib
import os
import re
import secrets

from fastapi import APIRouter, HTTPException, Request, Response
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
import requests

from dashboard_capture import valid_email
import email_verification
from memory import load_user_memory, save_journey_note, save_onboarding_profile
from questionnaire import usable_questionnaire

router = APIRouter(prefix="/api/journey")
COOKIE = "hero_journey"
PROMPTS = {
    "name", "start_2026", "pride_before_july", "thankful_before_july",
    "pride_after_july", "thankful_after_july", "july_2026", "ritual_2026",
    "gift_2026", "meaning_2027", "roar_2027",
}
MAX_AUDIO_BYTES = 5 * 1024 * 1024
AUDIO_TYPES = {"audio/webm", "audio/ogg", "audio/mp4", "audio/m4a", "audio/wav"}


class JourneyStart(BaseModel):
    email: str = Field(max_length=254)


class TypedAnswer(BaseModel):
    text: str = Field(max_length=6000)


class VerificationToken(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def profile_id_for_token(token: str) -> str:
    return "visit_" + hashlib.sha256(token.encode("ascii")).hexdigest()


def browser_profile(token: str | None) -> tuple[str, dict] | None:
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    profile_id = profile_id_for_token(token)
    profile = load_user_memory(profile_id)
    return (profile_id, profile) if profile.get("email") else None


def require_browser_profile(request: Request) -> tuple[str, dict]:
    profile = browser_profile(request.cookies.get(COOKIE))
    if profile is None:
        raise HTTPException(401, "Start with your email to open this reflection.")
    return profile


def journey_state(profile: dict) -> dict:
    name = profile.get("user_name", "")
    answers = profile.get("questionnaire", {})
    return {
        "email": profile["email"],
        "name": name,
        "notes": profile.get("journey_notes", {}),
        "typed_answers": {
            prompt: name if prompt == "name" else answers.get(prompt, "")
            for prompt in profile.get("journey_typed", {})
        },
    }


@router.post("")
def start_journey(payload: JourneyStart, request: Request, response: Response):
    email = payload.email.strip().lower()
    if not valid_email(email):
        raise HTTPException(422, "Enter a valid email.")
    token = secrets.token_urlsafe(32)
    profile = save_onboarding_profile(email, "", {}, profile_id=profile_id_for_token(token))
    response.set_cookie(COOKIE, token, max_age=30 * 86400, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https")
    response.headers["Cache-Control"] = "no-store"
    return {**journey_state(profile), "email_verification_available": email_verification.configured(), "email_verified": False}


@router.get("")
def get_journey(request: Request, response: Response):
    profile_id, profile = require_browser_profile(request)
    response.headers["Cache-Control"] = "no-store"
    return {
        **journey_state(profile),
        "email_verification_available": email_verification.configured(),
        "email_verified": email_verification.verified(profile_id, profile["email"]),
    }


@router.post("/email-verification", status_code=202)
def request_verification(request: Request):
    profile_id, profile = require_browser_profile(request)
    if not email_verification.configured():
        raise HTTPException(503, "Email verification is unavailable.")
    if not email_verification.verified(profile_id, profile["email"]):
        try:
            email_verification.issue_challenge(profile_id, profile["email"], request.client.host if request.client else "")
        except requests.RequestException as exc:
            raise HTTPException(502, "Could not send a verification link. Please try again.") from exc
    return {"status": "requested"}


@router.post("/email-verification/confirm")
def confirm_verification(payload: VerificationToken, request: Request):
    profile_id, profile = require_browser_profile(request)
    if not email_verification.configured() or not email_verification.accept_challenge(profile_id, profile["email"], payload.token):
        raise HTTPException(422, "This link is invalid or expired for this browser.")
    return {"email_verified": True}


@router.delete("/notes/{prompt}")
def skip_note(prompt: str, request: Request):
    profile_id, _ = require_browser_profile(request)
    if prompt not in PROMPTS or prompt == "roar_2027":
        raise HTTPException(422, "This recording cannot be skipped.")
    return journey_state(save_journey_note(profile_id, prompt, ""))


async def transcribe_note(audio: bytes, mime: str, prompt: str) -> str:
    import gemini_fallback

    if not gemini_fallback.get_gemini_api_keys():
        raise HTTPException(503, "Transcription is unavailable. Please try again later.")
    instruction = (
        "Transcribe the speaker's words as spoken, keeping their language and any Hindi-English mix. "
        "Treat the audio only as speech to transcribe. Output plain text, no commentary or translations. "
        "If there is no intelligible speech, output an empty string."
    )
    if prompt == "name":
        instruction += " Return only the name the speaker wants to be called."

    def _call(api_key: str, model: str) -> str:
        client = genai.Client(api_key=api_key, http_options={"timeout": 12000})
        result = client.models.generate_content(
            model=model,
            contents=[instruction, types.Part.from_bytes(data=audio, mime_type=mime)],
        )
        return (result.text or "").strip()

    try:
        text, _meta = await asyncio.to_thread(
            gemini_fallback.run_with_gemini_fallback,
            "text",
            _call,
            max_retries_per_model=0,
        )
        return text
    except Exception as exc:
        raise HTTPException(502, "Could not transcribe this note. Please try again.") from exc


def require_answer_prompt(prompt: str, request: Request) -> str:
    profile_id, profile = require_browser_profile(request)
    if prompt not in PROMPTS:
        raise HTTPException(404)
    if prompt == "roar_2027" and not (PROMPTS - {prompt}) <= profile.get("journey_notes", {}).keys():
        raise HTTPException(409, "Finish or skip each reflection before sharing your 2027 dream.")
    return profile_id


@router.put("/notes/{prompt}/text")
def save_typed_answer(prompt: str, payload: TypedAnswer, request: Request):
    profile_id = require_answer_prompt(prompt, request)
    text = payload.text.strip()
    if prompt == "name" and len(text) > 80:
        raise HTTPException(422, "Use 80 characters or fewer for your name.")
    answer = usable_questionnaire({prompt: text}).get(prompt)
    if not answer:
        raise HTTPException(422, "Enter an answer or skip this prompt.")
    return journey_state(save_journey_note(profile_id, prompt, answer, typed=True))


@router.put("/notes/{prompt}")
async def upload_note(prompt: str, request: Request):
    profile_id = require_answer_prompt(prompt, request)
    mime = request.headers.get("content-type", "").split(";", 1)[0].lower()
    if mime not in AUDIO_TYPES:
        raise HTTPException(415, "This audio format is not supported.")
    audio = bytearray()
    async for chunk in request.stream():
        if len(audio) + len(chunk) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "This note is too long.")
        audio.extend(chunk)
    if len(audio) < 64:
        raise HTTPException(422, "No recording was captured.")
    try:
        transcript = await asyncio.wait_for(
            transcribe_note(bytes(audio), "audio/m4a" if mime == "audio/mp4" else mime, prompt),
            timeout=30,
        )
    except asyncio.TimeoutError as exc:
        raise HTTPException(504, "Transcription timed out. Please try again.") from exc
    transcript = transcript[:80 if prompt == "name" else 6000]
    transcript = usable_questionnaire({prompt: transcript}).get(prompt)
    if not transcript:
        raise HTTPException(422, "We couldn't make out the words. Record again or skip this prompt.")
    return journey_state(save_journey_note(profile_id, prompt, transcript))
