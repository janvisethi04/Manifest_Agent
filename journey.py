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

from dashboard_capture import capture, valid_email
import email_verification
from memory import (
    load_user_memory, save_journey_call_id, save_journey_note, save_journey_skip_remaining,
    save_lead_id, save_onboarding_profile,
)
from questionnaire import usable_questionnaire
from uuid import UUID, uuid4
from datetime import datetime, timezone


def valid_lead_id(value: str) -> bool:
    try:
        UUID(value)
        return True
    except (ValueError, AttributeError):
        return False

router = APIRouter(prefix="/api/journey")
COOKIE = "hero_journey"
PROMPTS = {
    "name", "start_2026", "role_or_context", "q_2026_highlight", "thankful_before_july",
    "ritual_2026", "gift_2026", "q_2027_goal", "q_2027_blocker", "q_priority", "roar_2027",
}
MAX_AUDIO_BYTES = 5 * 1024 * 1024
AUDIO_TYPES = {"audio/webm", "audio/ogg", "audio/mp4", "audio/m4a", "audio/wav"}
TRANSCRIPTION_TIMEOUT = 34
logger = logging.getLogger(__name__)


class JourneyStart(BaseModel):
    email: str = Field(default="", max_length=254)
    lead_id: str = Field(default="", max_length=64)


class JourneyEmail(BaseModel):
    email: str = Field(max_length=254)


class TypedAnswer(BaseModel):
    text: str = Field(max_length=6000)
    from_recording: bool = False


class VerificationToken(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def profile_id_for_token(token: str) -> str:
    return "visit_" + hashlib.sha256(token.encode("ascii")).hexdigest()


def browser_profile(token: str | None) -> tuple[str, dict] | None:
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    profile_id = profile_id_for_token(token)
    profile = load_user_memory(profile_id)
    return (profile_id, profile) if profile.get("journey_started") else None


def require_browser_profile(request: Request) -> tuple[str, dict]:
    profile = browser_profile(request.cookies.get(COOKIE))
    if profile is None:
        raise HTTPException(401, "Start with your email to open this reflection.")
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


@router.post("")
async def start_journey(payload: JourneyStart, request: Request, response: Response):
    email = payload.email.strip().lower()
    if email and not valid_email(email):
        raise HTTPException(422, "Enter a valid email.")
    token = secrets.token_urlsafe(32)
    profile_id = profile_id_for_token(token)
    existing = await asyncio.to_thread(load_user_memory, profile_id)
    already_started = bool(existing.get("journey_started"))
    profile = await asyncio.to_thread(save_onboarding_profile, email, "", {}, profile_id=profile_id)
    lead_id = payload.lead_id.strip()
    if lead_id and valid_lead_id(lead_id):
        profile = await asyncio.to_thread(save_lead_id, profile_id, lead_id)
    lead_id_for_capture = profile.get("lead_id") or None
    response.set_cookie(COOKIE, token, max_age=30 * 86400, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https")
    response.headers["Cache-Control"] = "no-store"
    if not already_started:
        call_id = str(uuid4())
        await asyncio.to_thread(save_journey_call_id, profile_id, call_id)
        if valid_email(email):
            await capture("speech-to-speech", call_id, "journey", email=email,
                          enteredAt=datetime.now(timezone.utc).isoformat(), leadId=lead_id_for_capture)
    elif not existing.get("journey_call_id") and valid_email(email):
        # Self-heal: a profile can reach journey_started=True with no journey_call_id ever
        # persisted (e.g. this exact gap was hit on its original run, before this fallback
        # existed). Without this, every later answered/skipped progress capture for that
        # profile silently has nothing to attach to and the dashboard funnel view never
        # reflects real answers — even though the answers themselves save and reach the board
        # fine, since board generation reads local profile storage, not the dashboard capture.
        call_id = str(uuid4())
        await asyncio.to_thread(save_journey_call_id, profile_id, call_id)
        await capture("speech-to-speech", call_id, "journey", email=email,
                      enteredAt=datetime.now(timezone.utc).isoformat())
    return {**journey_state(profile), "email_verification_available": email_verification.configured(), "email_verified": False}


@router.put("/email")
async def save_journey_email(payload: JourneyEmail, request: Request):
    profile_id, existing = require_browser_profile(request)
    email = payload.email.strip().lower()
    if not valid_email(email):
        raise HTTPException(422, "Enter a valid email.")
    had_email_before = valid_email(existing.get("email", ""))
    had_call_id_before = bool(existing.get("journey_call_id"))
    profile = await asyncio.to_thread(save_onboarding_profile, email, "", {}, profile_id=profile_id)
    if not had_email_before or not had_call_id_before:
        # start_journey only fires the entry capture when email is already known at that point —
        # most real journeys set email here instead (JourneyStart.email defaults to ""), so this
        # is the actual first point a valid email+call_id pairing exists to send upstream. Also
        # self-heals a profile that already had an email but never got a journey_call_id saved
        # (see the matching fallback in start_journey) — without it, every later
        # answered/skipped progress capture for that profile would keep silently going nowhere.
        call_id = existing.get("journey_call_id")
        if not call_id:
            call_id = str(uuid4())
            await asyncio.to_thread(save_journey_call_id, profile_id, call_id)
        await capture("speech-to-speech", call_id, "journey", email=email,
                      enteredAt=existing.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                      leadId=profile.get("lead_id"))
    return {**journey_state(profile), "email_verification_available": email_verification.configured(),
            "email_verified": email_verification.verified(profile_id, profile["email"])}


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
async def skip_note(prompt: str, request: Request):
    profile_id, profile = require_browser_profile(request)
    if prompt not in PROMPTS:
        raise HTTPException(422, "This recording cannot be skipped.")
    if prompt == "name":
        raise HTTPException(422, "Please tell us your name — this one can't be skipped.")
    updated = await asyncio.to_thread(save_journey_note, profile_id, prompt, "", skipped=True)
    call_id = profile.get("journey_call_id")
    if call_id:
        await capture("speech-to-speech", call_id, "journey", progress={prompt: "skipped"}, leadId=profile.get("lead_id"))
    return journey_state(updated)


@router.post("/skip-remaining")
async def skip_remaining(request: Request):
    """Lets a user who typed just their name jump straight to email: marks every other
    reflection prompt (plus roar_2027) as skipped in one atomic call. Name is mandatory and
    is never touched here — it must already be saved via /notes/name(/text) first."""
    profile_id, profile = require_browser_profile(request)
    if not profile.get("user_name", "").strip():
        raise HTTPException(422, "Please tell us your name — this one can't be skipped.")
    remaining = {prompt for prompt in PROMPTS - {"name"} if not profile.get("journey_notes", {}).get(prompt)}
    updated = await asyncio.to_thread(save_journey_skip_remaining, profile_id, remaining)
    call_id = updated.get("journey_call_id")
    if call_id and remaining:
        await capture("speech-to-speech", call_id, "journey",
                      progress={prompt: "skipped" for prompt in remaining}, leadId=updated.get("lead_id"))
    return journey_state(updated)


async def transcribe_note(audio: bytes, mime: str, prompt: str) -> str:
    import gemini_fallback

    if not gemini_fallback.get_gemini_api_keys():
        raise HTTPException(503, "Transcription is unavailable. Please try again later.")
    instruction = (
        "Transcribe the speaker's words as spoken, keeping their language and any Hindi-English mix. "
        "If any part is in Hindi, write it phonetically in Roman/Latin script (e.g. 'kar de chal', "
        "not 'कर दे चल') — never output Devanagari script, and never translate Hindi into English. "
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
async def save_typed_answer(prompt: str, payload: TypedAnswer, request: Request):
    profile_id = require_answer_prompt(prompt, request)
    text = payload.text.strip()
    if payload.from_recording and prompt == "name":
        text = clean_recorded_name(text)
    if prompt == "name" and len(text) > 80:
        raise HTTPException(422, "Use 80 characters or fewer for your name.")
    answer = usable_questionnaire({prompt: text}).get(prompt)
    if not answer:
        raise HTTPException(422, "Enter an answer or skip this prompt.")
    updated = await asyncio.to_thread(save_journey_note, profile_id, prompt, answer, typed=not payload.from_recording)
    call_id = updated.get("journey_call_id")
    if call_id:
        await capture("speech-to-speech", call_id, "journey", progress={prompt: "answered"}, leadId=updated.get("lead_id"))
    return journey_state(updated)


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
    updated = await asyncio.to_thread(save_journey_note, profile_id, prompt, transcript)
    call_id = updated.get("journey_call_id")
    if call_id:
        await capture("speech-to-speech", call_id, "journey", progress={prompt: "answered"}, leadId=updated.get("lead_id"))
    return journey_state(updated)
