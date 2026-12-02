"""Multi-turn Q&A conversation test for Hero (Manifest 2027) via Gemini Live API."""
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

USER_TURNS = [
    "Hi Hero, I'm Janvi. Honestly samajh nahi aa raha 2027 ke baare mein kya bolun.",
    "Well in 2026, I had a tough deadline where everything broke, and I stayed up all night debugging until I shipped it myself.",
    "In 2027, I see myself sitting on my balcony in the morning, drinking coffee and reading a book, feeling super calm.",
    "I think I'd call that version of me 'Captain Janvi' — someone steady and building her own thing.",
    "Yes, that actually feels really clear and grounding now. Thank you!",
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
    config = build_live_config(voice_name="Aoede", user_name="Janvi")
    ctx, session, model = await open_live_session(client, config)
    print(f"MODEL: {model}\n")

    try:
        for i, user_msg in enumerate(USER_TURNS, 1):
            print(f"--- TURN {i} ---")
            print(f"USER: {user_msg}")
            await session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=user_msg)]),
                turn_complete=True,
            )
            hero_reply, audio_bytes = await get_hero_reply(session)
            print(f"HERO ({audio_bytes} audio bytes): {hero_reply}\n")
    finally:
        await ctx.__aexit__(None, None, None)


if __name__ == "__main__":
    asyncio.run(main())
