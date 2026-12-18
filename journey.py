"""Private, browser-scoped reflection priming."""

import asyncio
import hashlib
import logging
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
from memory import finish_journey_draft, load_user_memory, save_journey_note, save_onboarding_profile
from questionnaire import usable_questionnaire

router = APIRouter(prefix="/api/journey")
COOKIE = "hero_journey"
PROMPTS = {
    "name", "roles_2027", "role_or_context", "q_2026_highlight", "thankful_before_july",
    "ritual_2026", "gift_2026", "q_2027_goal", "q_2027_blocker", "q_priority", "roar_2027",
}
MAX_AUDIO_BYTES = 5 * 1024 * 1024
AUDIO_TYPES = {"audio/webm", "audio/ogg", "audio/mp4", "audio/m4a", "audio/wav"}
TRANSCRIPTION_TIMEOUT = 34
logger = logging.getLogger(__name__)


class JourneyStart(BaseModel):
    email: str = Field(max_length=254)
    finish_draft: bool = False


class TypedAnswer(BaseModel):
    text: str = Field(max_length=6000)
    from_recording: bool = False


class VerificationToken(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def profile_id_for_token(token: str) -> str:
    return "visit_" + hashlib.sha256(token.encode("ascii")).hexdigest()


def browser_profile(token: str | None, *, allow_draft: bool = False) -> tuple[str, dict] | None:
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    profile_id = profile_id_for_token(token)
    profile = load_user_memory(profile_id)
    return (profile_id, profile) if profile.get("email") or (allow_draft and profile.get("journey_draft")) else None


def require_browser_profile(request: Request, *, allow_draft: bool = False) -> tuple[str, dict]:
    profile = browser_profile(request.cookies.get(COOKIE), allow_draft=allow_draft)
    if profile is None:
        raise HTTPException(401, "Please reopen your reflection.")
    return profile


def journey_state(profile: dict) -> dict:
    name = profile.get("user_name", "")
    answers = profile.get("questionnaire", {})
    notes = profile.get("journey_notes", {})
    typed = profile.get("journey_typed", {})

    def answer_for(prompt: str) -> str:
        return name if prompt == "name" else answers.get(prompt, "")

    return {
        "email": profile["email"],
        "name": name,
        "notes": notes,
        "typed_answers": {prompt: answer_for(prompt) for prompt in typed},
        "recorded_answers": {prompt: answer_for(prompt) for prompt, saved in notes.items() if saved and prompt not in typed},
    }


def new_visit(request: Request, response: Response) -> str:
    token = secrets.token_urlsafe(32)
    response.set_cookie(COOKIE, token, max_age=30 * 86400, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https")
    response.headers["Cache-Control"] = "no-store"
    return profile_id_for_token(token)


@router.post("/draft")
def start_draft(request: Request, response: Response):
    profile = save_onboarding_profile("", "", {}, profile_id=new_visit(request, response))
    return journey_state(profile)


@router.post("")
def start_journey(payload: JourneyStart, request: Request, response: Response):
    email = payload.email.strip().lower()
    if not valid_email(email):
        raise HTTPException(422, "Enter a valid email.")
    if payload.finish_draft:
        profile_id, _ = require_browser_profile(request, allow_draft=True)
        profile = finish_journey_draft(profile_id, email)
        if profile is None:
            raise HTTPException(409, "This reflection has already been submitted.")
    else:
        profile = save_onboarding_profile(email, "", {}, profile_id=new_visit(request, response))
    response.headers["Cache-Control"] = "no-store"
    return {**journey_state(profile), "email_verification_available": email_verification.configured(), "email_verified": False}


@router.get("")
def get_journey(request: Request, response: Response):
    profile_id, profile = require_browser_profile(request, allow_draft=True)
    response.headers["Cache-Control"] = "no-store"
    return {
        **journey_state(profile),
        "email_verification_available": bool(profile["email"]) and email_verification.configured(),
        "email_verified": bool(profile["email"]) and email_verification.verified(profile_id, profile["email"]),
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
    profile_id, _ = require_browser_profile(request, allow_draft=prompt != "roar_2027")
    if prompt not in PROMPTS | {"start_2026"}:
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
    profile_id, profile = require_browser_profile(request, allow_draft=prompt != "roar_2027")
    if prompt not in PROMPTS | {"start_2026"}:
        raise HTTPException(404)
    notes = profile.get("journey_notes", {}).keys()
    required = PROMPTS - {"roar_2027"}
    if "start_2026" in notes:  # Legacy questionnaire
        required = required - {"roles_2027"}
    if prompt == "roar_2027" and not required <= notes:
        raise HTTPException(409, "Finish or skip each reflection before sharing your 2027 dream.")
    return profile_id


@router.put("/notes/{prompt}/text")
def save_typed_answer(prompt: str, payload: TypedAnswer, request: Request):
    profile_id = require_answer_prompt(prompt, request)
    text = payload.text.strip()
    if payload.from_recording and prompt == "name":
        text = clean_recorded_name(text)
    if prompt == "name" and len(text) > 80:
        raise HTTPException(422, "Use 80 characters or fewer for your name.")
    answer = usable_questionnaire({prompt: text}).get(prompt)
    if not answer:
        raise HTTPException(422, "Enter an answer or skip this prompt.")
    return journey_state(save_journey_note(profile_id, prompt, answer, typed=not payload.from_recording))


def clean_recorded_name(text: str) -> str:
    return re.sub(r"^(?:my name is|call me)\s+", "", text, flags=re.I).strip(" .!?")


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
            timeout=TRANSCRIPTION_TIMEOUT,
        )
    except asyncio.TimeoutError as exc:
        raise HTTPException(504, "Transcription timed out. Type your answer or retry the recording.") from exc
    if prompt == "name":
        transcript = clean_recorded_name(transcript)
    transcript = transcript[:80 if prompt == "name" else 6000]
    transcript = usable_questionnaire({prompt: transcript}).get(prompt)
    if not transcript:
        raise HTTPException(422, "We couldn't make out the words. Record again or skip this prompt.")
    return journey_state(save_journey_note(profile_id, prompt, transcript))
