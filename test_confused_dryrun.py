"""Dry-run test for Hero (Manifest 2027) with a genuinely confused, hesitant user."""
import asyncio
import os
from pathlib import Path
from dotenv import load_dotenv
from google import genai
from google.genai import types
from server import build_live_config, open_live_session

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
if not os.getenv("GEMINI_API_KEY"):
    load_dotenv(BASE_DIR.parent / "Manifest_2027-main" / ".env")

CONFUSED_USER_TURNS = [
    "Hi... uh, I'm Riya. Honestly I'm super confused right now, I don't even know what to say.",
    "2026? Nothing really happened, I just somehow got through the year. Nothing to be proud of.",
    "Hmm... well, in October my mom was unwell, and I handled both work and hospital visits alone for a week without panicking.",
    "2027? I have no clue... I just want peace and not feel so anxious all the time.",
    "Okay, if I picture a good day... maybe Sunday morning, making chai in a bright kitchen, phone on silent, feeling light.",
    "A nickname? Uh... maybe 'Steady Riya' or 'Peaceful Anchor'?",
    "Hearing it back like that actually makes me feel a lot calmer. Thank you!",
]


async def get_hero_reply(session) -> tuple[str, int]:
    transcript_parts = []
    audio_bytes = 0
    async for response in session.receive():
        sc = getattr(response, "server_content", None)
        if not sc:
            continue
        otx = getattr(sc, "output_transcription", None)
        if otx and getattr(otx, "text", None):
            transcript_parts.append(otx.text)
        mt = getattr(sc, "model_turn", None)
        if mt and getattr(mt, "parts", None):
            for part in mt.parts:
                ind = getattr(part, "inline_data", None)
                if ind and getattr(ind, "data", None):
                    audio_bytes += len(ind.data)
        if getattr(sc, "turn_complete", False):
            break
    return "".join(transcript_parts).strip(), audio_bytes


async def main():
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    assert api_key, "GEMINI_API_KEY not found"
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    config = build_live_config(voice_name="Aoede", user_name="Riya")
    ctx, session, model = await open_live_session(client, config)
    print(f"MODEL: {model}\n", flush=True)

    try:
        for i, user_msg in enumerate(CONFUSED_USER_TURNS, 1):
            print(f"--- TURN {i} ---", flush=True)
            print(f"USER: {user_msg}", flush=True)
            await session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=user_msg)]),
                turn_complete=True,
            )
            hero_reply, audio_bytes = await get_hero_reply(session)
            print(f"HERO ({audio_bytes} audio bytes): {hero_reply}\n", flush=True)
    finally:
        await ctx.__aexit__(None, None, None)


if __name__ == "__main__":
    asyncio.run(main())
