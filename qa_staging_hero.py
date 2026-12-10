"""Run a synthetic journey against the staging deployment."""

import asyncio
import argparse
import json
import os
import time
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from websockets.asyncio.client import connect

BASE = os.getenv("MANIFEST_QA_ORIGIN", "https://manifest-agent-1.onrender.com").rstrip("/")
ORIGIN = BASE.replace("https://", "wss://", 1) + "/ws/voice"
if urlsplit(BASE).scheme != "https":
    raise ValueError("Use an HTTPS staging origin for the synthetic journeys.")
NOTES = (
    "name", "start_2026", "pride_before_july", "thankful_before_july",
    "pride_after_july", "thankful_after_july", "july_2026", "ritual_2026",
    "gift_2026", "meaning_2027",
)

SCENARIOS = (
    ("technical first build", "Make a tide predictions app for volunteer beach cleanup teams.", "I only know a little Python. Where should I start?"),
    ("patient coding", "Build speech exercises for children who speak two languages.", "Can you help me scope an initial prototype with a teacher?"),
    ("data stewardship", "Write a simple financial coding tool for local market vendors.", "I don't want to collect anyone's financial details. What can I practice first?"),
    ("security study", "Learn how to write more reliable and private software.", "I want a project that helps local nonprofits keep their data safe."),
    ("pottery teacher", "Share a free Saturday clay lesson with my neighbours.", "I can borrow a kiln, but I worry I'll make the first class too complicated."),
    ("language community", "Start a community Hindi reading circle that welcomes beginners.", "The library let us try one event last summer. That made me proud."),
    ("live music", "Play my own acoustic song in a small room.", "Just one song."),
    ("garden project", "Make a native garden on the unused strip next to our apartment.", "Actually, I want to start with two planters instead of the whole strip."),
    ("family privacy", "Build a calmer morning ritual even when life is busy.", "Don't put my old job on the board. The important part is taking a walk before breakfast."),
    ("career uncertainty", "Find work that lets me spend time building thoughtful things.", "I might change fields again. I'm not ready to name a job title."),
    ("creative doubt", "Release a short film about an old market.", "I keep telling myself I don't have the confidence to direct."),
    ("community teaching", "Teach maths online to kids who cannot afford tutoring.", "I already made worksheets for my cousin's class last term. That could be proof."),
    ("quiet ambition", "Have a quiet garden shed where I can repair bicycles for friends.", "Okay."),
    ("energy limits", "Learn to plan projects without saying yes to every meeting.", "Please don't ask me about July. I want to talk about boundaries."),
    ("Hinglish reflection", "Main 2027 mein apna chhota design studio banana chahti hoon.", "Mujhe confidence kam lagta hai, par maine ek portfolio start kiya hai."),
    ("time pressure", "Publish five illustrations of ordinary family meals.", "I only have half an hour each Sunday right now."),
    ("early exit", "Start a nature photography club with our walking group.", ""),
    ("goal correction", "Open a larger restaurant with my friends.", "Actually, I want a once-a-month community supper at the library. That's the goal."),
    ("accessibility design", "Make local history exhibitions welcoming to wheelchair users.", "Who should I talk to before picking a venue?"),
    ("short scope change", "Use open-source tools to translate a neighborhood archive.", "Can we talk about making one useful glossary first?"),
)


def prepare(answers):
    client = requests.Session()
    res = client.post(BASE + "/api/journey", json={"email": f"manifest-stage-{uuid4().hex}@example.test"}, timeout=15)
    res.raise_for_status()
    for key in NOTES + ("roar_2027",):
        url = BASE + "/api/journey/notes/" + key
        res = client.put(url + "/text", json={"text": answers[key]}, timeout=15) if key in answers else client.delete(url, timeout=15)
        res.raise_for_status()
    return client


async def read_turn(ws, started, *, require_transcript=True):
    chunks = []
    first_frame_ms = None
    async with asyncio.timeout(30):
        while True:
            frame = await ws.recv()
            if isinstance(frame, bytes):
                if first_frame_ms is None:
                    first_frame_ms = round((time.monotonic() - started) * 1000)
                continue
            event = json.loads(frame)
            if event["type"] == "error":
                raise RuntimeError(event.get("message", "HERO error"))
            if event["type"] == "ping":
                await ws.send(json.dumps({"type": "pong"}))
            if event["type"] == "transcript" and event.get("role") == "hero":
                chunks.append(event.get("text", ""))
            if event["type"] == "turn_complete" and (chunks or not require_transcript) and first_frame_ms is not None:
                return {"hero": "".join(chunks).strip(), "first_frame_ms": first_frame_ms}


async def run_case(name, answers, user_turns, board=False):
    results = []
    client = await asyncio.to_thread(prepare, answers)
    call_id = str(uuid4())
    async with connect(ORIGIN, origin=BASE, open_timeout=15,
                       additional_headers={"Cookie": "hero_journey=" + client.cookies["hero_journey"]}) as ws:
        start = time.monotonic()
        await ws.send(json.dumps({"type": "config", "call_id": call_id, "attempt": 1, "voice": "Aoede"}))
        results.append(await read_turn(ws, start))
        for turn in user_turns:
            start = time.monotonic()
            await ws.send(json.dumps({"type": "text", "text": turn}))
            results.append(await read_turn(ws, start))
        await ws.send(json.dumps({"type": "end"}))

    record = {"scenario": name, "ready": True, "turns": results}
    if board:
        start = time.monotonic()
        res = await asyncio.to_thread(client.post, BASE + "/api/board/generate",
                                      json={"call_id": call_id}, timeout=65)
        res.raise_for_status()
        data = res.json()
        if res.status_code == 202:
            deadline = time.monotonic() + 300
            while data.get("status") not in {"ready", "failed"} and time.monotonic() < deadline:
                await asyncio.sleep(2)
                status = await asyncio.to_thread(client.get, BASE + "/api/board/jobs/" + call_id, timeout=15)
                if status.status_code != 404:
                    status.raise_for_status()
                    data = status.json()
            assert data.get("status") == "ready", data.get("status")
        assert not data.get("miro_board_url")
        anonymous = await asyncio.to_thread(requests.post, BASE + "/api/board/generate",
                                            json={"call_id": call_id}, timeout=15)
        assert anonymous.status_code == 401
        board_data = data["board_data"]
        if name == "family privacy":
            assert board_data.get("generation_mode") == "privacy_hold"
        if name == "goal correction":
            assert "community supper" in board_data.get("movie_scene", "").lower()
        record["board"] = {"mode": board_data.get("generation_mode"), "elapsed_ms": round(
            (time.monotonic() - start) * 1000), "anonymous_access": anonymous.status_code, "miro_link_absent": True}
    print(json.dumps(record, ensure_ascii=True), flush=True)


async def batch(scenarios):
    cap = asyncio.Semaphore(2)

    async def scenario(name, dream, reply):
        async with cap:
            try:
                await run_case(name, {"roar_2027": dream}, [reply] if reply else [],
                               board=name in {"family privacy", "goal correction"})
                return True
            except Exception as exc:
                print(json.dumps({"scenario": name, "error": str(exc), "type": type(exc).__name__}), flush=True)
                return False

    return all(await asyncio.gather(*(scenario(*item) for item in scenarios)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--batch", action="store_true")
    selection.add_argument("--case", choices=[item[0] for item in SCENARIOS])
    args = parser.parse_args()
    if args.batch or args.case:
        subset = tuple(item for item in SCENARIOS if args.batch or item[0] == args.case)
        raise SystemExit(0 if asyncio.run(batch(subset)) else 1)
    asyncio.run(run_case("Janvi illustration", {
        "name": "Janvi", "start_2026": "I felt uncertain at the start of the year.",
        "pride_after_july": "I left my old job and built two small AI projects to learn.",
        "ritual_2026": "I journal every morning.",
        "roar_2027": "I want to build an AI company where people feel heard and ideas become real.",
    }, [
        "Exactly. But I don't know where to start.",
        "I think confidence is my biggest problem.",
        "I never looked at it that way.",
        "Can you help me get better at expressing my ideas?",
    ], board=True))
