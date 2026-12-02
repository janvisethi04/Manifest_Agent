"""
Hero (Manifest 2027) — Native Speech-to-Speech Server
Bridges browser WebSocket audio/text to Gemini Live API for natural,
human-like, real-time voice conversations in English and Hinglish.
"""
import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from google import genai
from google.genai import types

from memory import load_user_memory, save_session_and_summarize
from prompts import HERO_SYSTEM_INSTRUCTION

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s")
logger = logging.getLogger("hero-live")

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
if not os.getenv("GEMINI_API_KEY"):
    fallback_env = BASE_DIR.parent / "Manifest_2027-main" / ".env"
    if fallback_env.exists():
        load_dotenv(fallback_env)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
DEFAULT_LIVE_MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-2.5-flash-native-audio-preview-09-2025").strip()
FALLBACK_LIVE_MODELS = [
    DEFAULT_LIVE_MODEL,
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "gemini-2.5-flash-native-audio-latest",
    "gemini-2.0-flash-live-001",
    "gemini-2.0-flash-exp",
]

app = FastAPI(title="Hero — Manifest 2027 Speech-to-Speech")
STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico")
async def favicon():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#06b6d4"/><stop offset="55%" stop-color="#6366f1"/>'
        '<stop offset="100%" stop-color="#ec4899"/></linearGradient></defs>'
        '<circle cx="32" cy="32" r="30" fill="url(#g)"/>'
        '<circle cx="32" cy="32" r="25" fill="#ffffff"/>'
        '<text x="32" y="40" text-anchor="middle" font-family="Arial,sans-serif" '
        'font-weight="700" font-size="26" fill="#6366f1">M</text></svg>'
    )
    return Response(content=svg, media_type="image/svg+xml")


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "gemini_configured": bool(GEMINI_API_KEY),
        "default_model": DEFAULT_LIVE_MODEL,
    }


@app.get("/api/memory/{user_name}")
async def get_memory(user_name: str):
    data = load_user_memory(user_name)
    return {
        "user_name": data.get("user_name"),
        "has_memory": bool(data.get("summary")),
        "summary": data.get("summary", ""),
        "session_count": len(data.get("sessions", [])),
    }


def build_live_config(voice_name: str = "Aoede", user_name: Optional[str] = None) -> types.LiveConnectConfig:
    instruction = HERO_SYSTEM_INSTRUCTION
    if user_name:
        instruction += f"\n\nCONTEXT:\nThe user's name is {user_name}. Greet them warmly by name."
        mem = load_user_memory(user_name)
        if mem.get("summary"):
            instruction += (
                "\n\nPREVIOUS CONVERSATION MEMORY (use naturally without sounding robotic):\n"
                f"{mem['summary']}"
            )

    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=types.Content(parts=[types.Part(text=instruction)]),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice_name)
            )
        ),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                silence_duration_ms=300,
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(language_codes=["en-US"]),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )


def _has_non_latin_script(text: str) -> bool:
    return bool(re.search(r"[\u0900-\u0DFF\u0600-\u06FF]", text or ""))


def _to_english_sync(api_key: str, text: str) -> str:
    if not text or not _has_non_latin_script(text):
        return text
    try:
        c = genai.Client(api_key=api_key)
        resp = c.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=(
                "Convert this speech-to-text into natural English ONLY. "
                "If it is Indian-accented English written phonetically in Devanagari/other script, "
                "restore the exact English words. If it is Hindi/another language, translate it to "
                "clean English. Return ONLY the plain English text with no quotes:\n" + text
            ),
        )
        if getattr(resp, "text", None):
            return resp.text.strip().strip('"').strip("'")
    except Exception as exc:
        logger.warning("Transliteration failed: %s", exc)
    return text


async def open_live_session(client: genai.Client, config: types.LiveConnectConfig):
    """Try configured live models in order until one connects cleanly."""
    seen = set()
    last_err = None
    for model in FALLBACK_LIVE_MODELS:
        if not model or model in seen:
            continue
        seen.add(model)
        try:
            ctx = client.aio.live.connect(model=model, config=config)
            session = await ctx.__aenter__()
            logger.info("Connected to Gemini Live API using model: %s", model)
            return ctx, session, model
        except Exception as exc:
            logger.warning("Model %s failed to connect: %s", model, exc)
            last_err = exc
    raise RuntimeError(f"Could not connect to any Gemini Live model: {last_err}")


@app.websocket("/ws/voice")
async def voice_ws(websocket: WebSocket):
    await websocket.accept()

    if not GEMINI_API_KEY:
        await websocket.send_json({
            "type": "error",
            "message": "GEMINI_API_KEY is missing. Please add it to .env.",
        })
        await websocket.close()
        return

    voice_name = "Aoede"
    user_name = None

    # Wait briefly for optional initial config frame from client
    try:
        init_raw = await asyncio.wait_for(websocket.receive_text(), timeout=2.0)
        init_msg = json.loads(init_raw)
        if init_msg.get("type") == "config":
            voice_name = init_msg.get("voice") or "Aoede"
            user_name = (init_msg.get("user_name") or "").strip() or None
    except asyncio.TimeoutError:
        pass
    except Exception:
        pass

    client = genai.Client(api_key=GEMINI_API_KEY, http_options={"api_version": "v1beta"})
    config = build_live_config(voice_name=voice_name, user_name=user_name)

    ctx = None
    session = None
    transcript_log = []

    def record_turn(role: str, text: str):
        if not text:
            return
        if transcript_log and transcript_log[-1]["role"] == role:
            transcript_log[-1]["text"] += text
        else:
            transcript_log.append({"role": role, "text": text})

    try:
        ctx, session, active_model = await open_live_session(client, config)
        await websocket.send_json({"type": "ready", "model": active_model, "voice": voice_name})

        # Trigger Hero's warm opening greeting right away
        if user_name:
            opener_text = f"Hey Hero, I'm {user_name} and I just joined the call. Give a warm welcome in English and start gently."
        else:
            opener_text = "Hey Hero, I just joined the call. Give a warm welcome in English and ask for my name first before asking about 2026 or 2027."
        await session.send_client_content(
            turns=types.Content(
                role="user",
                parts=[types.Part(text=opener_text)],
            ),
            turn_complete=True,
        )

        async def browser_to_gemini():
            try:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        break
                    if "bytes" in message and message["bytes"] is not None:
                        await session.send_realtime_input(
                            audio=types.Blob(data=message["bytes"], mime_type="audio/pcm;rate=16000")
                        )
                    elif "text" in message and message["text"] is not None:
                        data = json.loads(message["text"])
                        msg_type = data.get("type")
                        if msg_type == "text" and data.get("text"):
                            record_turn("user", data["text"])
                            await session.send_client_content(
                                turns=types.Content(
                                    role="user",
                                    parts=[types.Part(text=data["text"])],
                                ),
                                turn_complete=True,
                            )
                        elif msg_type == "end":
                            break
            except WebSocketDisconnect:
                pass
            except Exception as exc:
                logger.error("browser_to_gemini error: %s", exc)

        async def gemini_to_browser():
            pending_user_chunks = []
            held_non_latin = False

            def schedule_flush_user_tx():
                nonlocal held_non_latin
                if not pending_user_chunks:
                    held_non_latin = False
                    return
                raw_tx = "".join(pending_user_chunks).strip()
                pending_user_chunks.clear()
                was_held = held_non_latin
                held_non_latin = False
                if not raw_tx:
                    return

                async def _bg_flush():
                    if _has_non_latin_script(raw_tx):
                        eng_tx = await asyncio.to_thread(_to_english_sync, GEMINI_API_KEY, raw_tx)
                        if eng_tx:
                            if transcript_log and transcript_log[-1]["role"] == "user":
                                transcript_log[-1]["text"] = eng_tx
                            else:
                                record_turn("user", eng_tx)
                            try:
                                await websocket.send_json({
                                    "type": "transcript" if was_held else "replace_user_transcript",
                                    "role": "user",
                                    "text": eng_tx,
                                })
                            except Exception:
                                pass

                asyncio.create_task(_bg_flush())

            try:
                while True:
                    async for response in session.receive():
                        server_content = getattr(response, "server_content", None)
                        if not server_content:
                            continue

                        if getattr(server_content, "interrupted", False):
                            pending_user_chunks.clear()
                            held_non_latin = False
                            await websocket.send_json({"type": "interrupted"})

                        input_tx = getattr(server_content, "input_transcription", None)
                        if input_tx and getattr(input_tx, "text", None):
                            tx_text = re.sub(r"<noise>", "", input_tx.text, flags=re.IGNORECASE)
                            if tx_text.strip():
                                pending_user_chunks.append(tx_text)
                                if _has_non_latin_script(tx_text) or held_non_latin:
                                    # Hold non-English script until converted to English
                                    held_non_latin = True
                                else:
                                    record_turn("user", tx_text)
                                    await websocket.send_json({
                                        "type": "transcript",
                                        "role": "user",
                                        "text": tx_text,
                                    })

                        output_tx = getattr(server_content, "output_transcription", None)
                        if output_tx and getattr(output_tx, "text", None):
                            schedule_flush_user_tx()
                            record_turn("hero", output_tx.text)
                            await websocket.send_json({
                                "type": "transcript",
                                "role": "hero",
                                "text": output_tx.text,
                            })

                        model_turn = getattr(server_content, "model_turn", None)
                        if model_turn and getattr(model_turn, "parts", None):
                            schedule_flush_user_tx()
                            for part in model_turn.parts:
                                inline_data = getattr(part, "inline_data", None)
                                if inline_data and getattr(inline_data, "data", None):
                                    await websocket.send_bytes(inline_data.data)

                        if getattr(server_content, "turn_complete", False):
                            schedule_flush_user_tx()
                            await websocket.send_json({"type": "turn_complete"})
            except WebSocketDisconnect:
                pass
            except Exception as exc:
                logger.error("gemini_to_browser error: %s", exc)
                try:
                    await websocket.send_json({"type": "error", "message": str(exc)})
                except Exception:
                    pass

        async def keepalive():
            try:
                while True:
                    await asyncio.sleep(20)
                    await websocket.send_json({"type": "ping"})
            except Exception:
                pass

        await asyncio.gather(browser_to_gemini(), gemini_to_browser(), keepalive())

    except Exception as exc:
        logger.error("Voice session error: %s", exc)
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
        except Exception:
            pass
    finally:
        if transcript_log:
            try:
                await asyncio.to_thread(
                    save_session_and_summarize,
                    GEMINI_API_KEY,
                    user_name,
                    transcript_log,
                )
            except Exception as exc:
                logger.warning("Failed to save session memory: %s", exc)
        if ctx is not None:
            try:
                await ctx.__aexit__(None, None, None)
            except Exception:
                pass
        try:
            await websocket.close()
        except Exception:
            pass
