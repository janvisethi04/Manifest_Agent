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
    "Hey Hero! Main Janvi hoon. Honestly 2027 ko leke thoda confused aur nervous hoon.",
    "2026 mein ek tough time tha jab mera project deadline pe atak gaya tha, par maine raat bhar ruk ke usse khud debug karke launch kar diya.",
    "2027 mein main dekhti hoon ki main apni ek cozy sea-facing balcony pe subah coffee pee rahi hoon, apna khud ka AI product run kar rahi hoon, aur bilkul calm feel kar rahi hoon.",
    "Haha, us 2027 version ko main 'Calm Builder' ya 'Captain Janvi' bolna chahungi!",
    "Haan yaar, ab kaafi clear aur ready lag raha hai. Thank you!",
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
