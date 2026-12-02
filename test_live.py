"""Quick smoke test for Hero Gemini Live API Speech-to-Speech session."""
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


async def main():
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    assert api_key, "GEMINI_API_KEY not found"
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    config = build_live_config(voice_name="Aoede", user_name="Janvi")
    ctx, session, model = await open_live_session(client, config)
    print(f"Connected model: {model}")

    audio_bytes = 0
    transcript_parts = []
    try:
        await session.send_client_content(
            turns=types.Content(
                role="user",
                parts=[types.Part(text="Hey Hero, main thoda nervous hoon 2027 ko leke.")],
            ),
            turn_complete=True,
        )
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
    finally:
        await ctx.__aexit__(None, None, None)

    print(f"Audio bytes received: {audio_bytes}")
    print(f"Hero transcript: {''.join(transcript_parts)}")
    assert audio_bytes > 0, "Expected audio bytes from Gemini Live API"


if __name__ == "__main__":
    asyncio.run(main())
