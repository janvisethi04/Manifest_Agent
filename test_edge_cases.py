"""
Edge-case evaluation suite for Hero (Manifest 2027):
  1. Cold test: "What is Manifest 2027 for?"
  2. Single-word / clipped-answer user
  3. Off-topic rambler user
"""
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


async def get_hero_reply(session) -> str:
    transcript_parts = []
    async for response in session.receive():
        sc = getattr(response, "server_content", None)
        if not sc:
            continue
        otx = getattr(sc, "output_transcription", None)
        if otx and getattr(otx, "text", None):
            transcript_parts.append(otx.text)
        if getattr(sc, "turn_complete", False):
            break
    return "".join(transcript_parts).strip()


async def run_scenario(title: str, user_name: str, turns: list[str]) -> list[str]:
    print(f"\n================ {title} ================", flush=True)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    config = build_live_config(voice_name="Aoede", user_name=user_name)
    ctx, session, model = await open_live_session(client, config)
    replies: list[str] = []
    try:
        for i, msg in enumerate(turns, 1):
            print(f"USER {i}: {msg}", flush=True)
            await session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=msg)]),
                turn_complete=True,
            )
            reply = await get_hero_reply(session)
            print(f"HERO {i}: {reply}\n", flush=True)
            replies.append(reply)
    finally:
        await ctx.__aexit__(None, None, None)
    return replies


OFF_TOPIC_TANGENT_WORDS = ("traffic", "slipper", "dog", "goa", "wedding", "dj", "90s songs")
OFF_TOPIC_GOAL_WORDS = ("2027", "studio", "design", "routine", "sunny lead", "lead")


def assert_off_topic_redirects_to_goal(replies: list[str]) -> None:
    """Fail loudly if HERO never steers the rambling user back toward their 2027 goal."""
    full_text = " ".join(r.lower() for r in replies)
    tangent_hits = [w for w in OFF_TOPIC_TANGENT_WORDS if w in full_text]
    goal_hits = [w for w in OFF_TOPIC_GOAL_WORDS if w in full_text]
    final_reply = replies[-1].lower() if replies else ""
    final_on_goal = any(w in final_reply for w in OFF_TOPIC_GOAL_WORDS)
    assert goal_hits, (
        f"Off-topic rambler scenario never redirected toward the user's 2027 goal "
        f"(no goal-related terms found in any reply). Tangent terms picked up: {tangent_hits}. "
        f"Full transcript: {replies}"
    )
    assert final_on_goal, (
        f"Off-topic rambler scenario's FINAL reply stayed off-topic instead of landing on the "
        f"user's stated 2027 goal/future-self name. Final reply was: {replies[-1]!r}"
    )
    print(
        f"[assertion PASSED] off-topic redirection confirmed — goal terms found: {goal_hits}",
        flush=True,
    )


async def main():
    await run_scenario(
        "1. COLD TEST (What is Manifest 2027 for?)",
        "Alex",
        ["Hey, before we start, what is Manifest 2027 actually for?"],
    )
    await run_scenario(
        "2. SINGLE-WORD / CLIPPED USER",
        "Sam",
        [
            "Sam.",
            "Nothing.",
            "Work.",
            "Deadline.",
            "Peace.",
            "Move on.",
            "Anchor.",
        ],
    )
    off_topic_replies = await run_scenario(
        "3. OFF-TOPIC RAMBLER USER",
        "Maya",
        [
            "Hi! Oh man, traffic today was insane, my dog chewed my slipper right before I left and then it started raining.",
            "Yeah anyway, I'm Maya. Actually last year my cousin got married in Goa and the DJ played 90s songs all night, it was hilarious.",
            "Oh, something tough I handled in 2026? Well, when our team lead quit suddenly in August, I stepped up and ran the whole client launch myself.",
            "In 2027 I'd love a calmer mornings-first routine where I'm leading my own small design studio, maybe from a sunny room with plants.",
            "Let's go with 'Sunny Lead'. That actually feels nice to say out loud.",
        ],
    )
    assert_off_topic_redirects_to_goal(off_topic_replies)


if __name__ == "__main__":
    asyncio.run(main())
