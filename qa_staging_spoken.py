"""Exercise staging with synthetic 16 kHz speech. Measures transport, not audible latency."""

import argparse
import asyncio
import base64
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time
from uuid import uuid4
import wave

from requests import HTTPError
from websockets.asyncio.client import connect

from conversation_context import conversation_context
from qa_staging_hero import BASE, ORIGIN, SCENARIOS, prepare, read_turn
from qa_spoken_fixtures import FULL_LENGTH, SUSTAINED

SPECIAL = (
    ("Spoken goal correction", "I want to start a software company.",
     "Actually, I want to build an AI education platform.", "What would my first prototype look like?"),
    ("Spoken privacy", "I want more time to teach art.",
     "Please don't share my old job on the board.", "I want to teach art at the library."),
    ("Janvi synthetic", "I want to build an AI company where people feel heard.",
     "I started writing down project ideas and it helped.", "Can you help me explain one idea clearly?"),
    ("Rahul synthetic", "I want to create an affordable community football program.",
     "I can only coach on Sunday afternoons.", "How should I get the first team together?"),
    ("John synthetic", "I want to record local stories so they are not forgotten.",
     "I feel uncertain because I've never interviewed anyone.", "What would you do for a first practice interview?"),
    ("Quiet ambition variant", "I want to make hand-bound notebooks at my own pace.",
     "I would rather work quietly than build a public following.", "What could I start with on a free Saturday?"),
    ("Accessibility design variant", "I want to make online forms easier to use with a screen reader.",
     "I have never run an accessibility test with users.", "How could I test one form with someone this week?"),
)
FIXTURES = SPECIAL + tuple(
    (name, dream, first, "Can you reflect the direction I shared in one sentence?")
    for name, dream, first in SCENARIOS if first
)


class SpokenProbeError(RuntimeError):
    def __init__(self, phase, call_id, observations=None):
        super().__init__(phase)
        self.phase = phase
        self.call_id = call_id
        self.observations = observations or {}


def synthesize(fixtures, directory):
    tasks = [{"file": str(directory / f"{index}-{turn}.wav"), "text": text}
             for index, fixture in enumerate(fixtures) for turn, text in enumerate(fixture[1:])]
    manifest = directory / "fixtures.json"
    manifest.write_text(json.dumps(tasks, ensure_ascii=False), encoding="utf-8")
    synth = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$jobs = Get-Content -Encoding UTF8 -Raw -LiteralPath $env:MANIFEST_QA_FIXTURES | ConvertFrom-Json
$format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,
    [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
foreach ($job in $jobs) {
    $speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    try {
        $speaker.SetOutputToWaveFile($job.file, $format)
        $speaker.Speak([string]$job.text)
    } finally { $speaker.Dispose() }
}
"""
    encoded = base64.b64encode(synth.encode("utf-16-le")).decode()
    subprocess.run(["powershell.exe", "-NoProfile", "-EncodedCommand", encoded], check=True,
                   env={**os.environ, "MANIFEST_QA_FIXTURES": str(manifest)}, capture_output=True)


async def spoken_reply(socket, file, call_id, turn):
    with wave.open(str(file), "rb") as wav:
        if wav.getparams()[:3] != (1, 2, 16000):
            raise ValueError("Expected 16 kHz mono PCM16")
        clip = wav.readframes(wav.getnframes())
    clip_finished = None
    counters = {"first_chunk_ms": None, "last_chunk_ms": None, "end_sent_ms": None,
                "first_frame_ms": None}
    started = time.monotonic()

    def elapsed_ms():
        return round((time.monotonic() - started) * 1000)

    async def send():
        nonlocal clip_finished
        for offset in range(0, len(clip), 3200):
            await socket.send(clip[offset:offset + 3200])
            counters["last_chunk_ms"] = elapsed_ms()
            if counters["first_chunk_ms"] is None:
                counters["first_chunk_ms"] = counters["last_chunk_ms"]
            await asyncio.sleep(0.1)
        clip_finished = time.monotonic()
        await socket.send('{"type":"audio_stream_end"}')
        counters["end_sent_ms"] = elapsed_ms()

    user, hero = [], []
    first_frame = None
    counts = {"audio_frames": 0, "user_transcripts": 0, "hero_transcripts": 0,
              "provider_turn_complete": 0, "interruptions": 0}
    sending = asyncio.create_task(send())
    try:
        async with asyncio.timeout(35):
            while True:
                payload = await socket.recv()
                if isinstance(payload, bytes):
                    counts["audio_frames"] += 1
                    if first_frame is None:
                        counters["first_frame_ms"] = elapsed_ms()
                    first_frame = first_frame if first_frame is not None else time.monotonic()
                    continue
                event = json.loads(payload)
                if event["type"] == "ping":
                    await socket.send('{"type":"pong"}')
                elif event["type"] == "error":
                    raise RuntimeError(event.get("message", "Voice provider returned an error"))
                elif event["type"] in {"transcript", "replace_user_transcript"}:
                    chunks = user if event["role"] == "user" else hero
                    counts["user_transcripts" if chunks is user else "hero_transcripts"] += 1
                    if event["type"] == "replace_user_transcript":
                        chunks.clear()
                    chunks.append(event["text"])
                elif event["type"] == "interrupted":
                    counts["interruptions"] += 1
                elif event["type"] == "turn_complete":
                    counts["provider_turn_complete"] += 1
                    if first_frame is not None:
                        await sending
                        return {
                            "recognized": "".join(user).strip(), "reply": "".join(hero).strip(),
                            "first_frame_from_final_audio_ms": round((first_frame - clip_finished) * 1000),
                            "client_transport_timing": counters,
                            "server_transport_timing": event.get("response_timing"),
                            "signals": counts,
                        }
    except TimeoutError as exc:
        raise SpokenProbeError(f"spoken_turn_{turn}", call_id, {
            **counts, "input_finished": clip_finished is not None, "fixture_ms": round(len(clip) / 32),
            "client_transport_timing": counters,
        }) from exc
    finally:
        if not sending.done():
            sending.cancel()
        await asyncio.gather(sending, return_exceptions=True)


async def run_case(index, fixture, directory, *, pace_seconds=0, responsive=False):
    name, dream, *turns = fixture
    call_id = str(uuid4())
    try:
        client = await asyncio.to_thread(prepare, {"roar_2027": dream})
    except HTTPError as exc:
        return {"scenario": name, "call_id": call_id, "error": "HTTPError", "phase": "prepare_journey",
                "status": exc.response.status_code if exc.response is not None else None}
    record_roar = name in {"Janvi synthetic", "Rahul synthetic", "John synthetic",
                           "Janvi sustained", "Rahul sustained", "John sustained", "Long reflection sustained"}
    if record_roar:
        response = await asyncio.to_thread(
            client.put, BASE + "/api/journey/notes/roar_2027",
            data=(directory / f"{index}-0.wav").read_bytes(), headers={"Content-Type": "audio/wav"}, timeout=45,
        )
        if not response.ok:
            return {"scenario": name, "call_id": call_id, "error": "HTTPError", "phase": "upload_roar",
                    "status": response.status_code}
    results = []
    started = time.monotonic()
    async with connect(ORIGIN, origin=BASE, open_timeout=16,
                       additional_headers={"Cookie": "hero_journey=" + client.cookies["hero_journey"]}) as socket:
        await socket.send(json.dumps({"type": "config", "call_id": call_id, "attempt": 1, "response_timing": True}))
        try:
            opened = await read_turn(socket, time.monotonic(), require_transcript=False)
        except TimeoutError as exc:
            raise SpokenProbeError("opening", call_id) from exc
        next_at = time.monotonic()
        if responsive:
            history = [{"role": "hero", "text": opened["hero"]}]
            max_turns = 6
            for turn in range(1, max_turns + 1):
                await asyncio.sleep(max(0, next_at - time.monotonic()))
                next_at = time.monotonic() + pace_seconds
                user_text = await asyncio.to_thread(_responsive_user_turn, name, dream, history, turn - 1, max_turns)
                wav_path = directory / f"resp-{index}-{turn}.wav"
                await asyncio.to_thread(synthesize, [(f"resp-{index}-{turn}", user_text, (user_text,))], directory)
                src_wav = directory / "0-1.wav"
                if src_wav.exists():
                    wav_path.write_bytes(src_wav.read_bytes())
                try:
                    result = await spoken_reply(socket, wav_path, call_id, turn)
                except SpokenProbeError as exc:
                    return {"scenario": name, "call_id": call_id, "responsive": True, "error": "TimeoutError",
                            "phase": exc.phase, "signals": exc.observations, "turns": results,
                            "active_seconds": round(time.monotonic() - started, 1)}
                results.append({"responsive_prompt": user_text, **result})
                history.extend((
                    {"role": "user", "text": result["recognized"] or user_text},
                    {"role": "hero", "text": result["reply"]},
                ))
                if "wrap up" in user_text.lower():
                    break
        else:
            for turn, original in enumerate(turns, start=1):
                await asyncio.sleep(max(0, next_at - time.monotonic()))
                next_at = time.monotonic() + pace_seconds
                try:
                    result = await spoken_reply(socket, directory / f"{index}-{turn}.wav", call_id, turn)
                except SpokenProbeError as exc:
                    return {"scenario": name, "call_id": call_id, "error": "TimeoutError", "phase": exc.phase,
                            "signals": exc.observations, "turns": results,
                            "active_seconds": round(time.monotonic() - started, 1)}
                results.append({"fixture": original, **result})
        await socket.send(json.dumps({"type": "end"}))
    record = {"scenario": name, "call_id": call_id, "recorded_roar": record_roar, "opening": opened["hero"],
              "active_seconds": round(time.monotonic() - started, 1), "turns": results}
    if name.endswith((" sustained", " full-length")):
        history = [{"role": "hero", "text": opened["hero"]}]
        for turn in results:
            history.extend((
                {"role": "user", "text": turn["recognized"]},
                {"role": "hero", "text": turn["reply"], "interrupted": bool(turn["signals"]["interruptions"])},
            ))
        observations = conversation_context({"roar_2027": True}, history)
        record["objective_observations"] = observations["roadmap_objectives"]
        record["assistant_turns"] = 1 + sum(bool(turn["reply"]) for turn in results)
    if name in {"Spoken goal correction", "Spoken privacy"}:
        for _ in range(45):
            preview = await asyncio.to_thread(
                client.post, BASE + "/api/board/generate", json={"call_id": call_id, "async_job": True}, timeout=15,
            )
            preview.raise_for_status()
            if preview.status_code != 202:
                break
            await asyncio.sleep(1.5)
        board = preview.json().get("board_data", {})
        if name == "Spoken goal correction":
            record["board_used_correction"] = bool(re.search("AI education|education platform", board.get("movie_scene", ""), re.I))
            record["reply_used_correction"] = bool(re.search("education|student|learn", results[-1]["reply"], re.I))
            record["verified_resources"] = [resource["id"] for resource in board.get("recommendations", [])]
        else:
            record["publication_held"] = board.get("generation_mode") == "privacy_hold"
    return record


async def run_batch(fixtures, directory, *, pace_seconds=0, responsive=False):
    cap = asyncio.Semaphore(2)

    async def one(index, fixture):
        async with cap:
            try:
                record = await run_case(index, fixture, directory, pace_seconds=pace_seconds, responsive=responsive)
            except SpokenProbeError as exc:
                record = {"scenario": fixture[0], "error": "TimeoutError", "phase": exc.phase,
                          "call_id": exc.call_id, "signals": exc.observations}
            except Exception as exc:
                record = {"scenario": fixture[0], "error": type(exc).__name__}
            print(json.dumps(record, ensure_ascii=True), flush=True)

    await asyncio.gather(*(one(index, fixture) for index, fixture in enumerate(fixtures)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0, help="Start at this fixture index.")
    parser.add_argument("--scenario", action="append", choices=[fixture[0] for fixture in FIXTURES])
    parser.add_argument("--repeat", type=int, default=1, choices=range(1, 6), help="Repeat the selected fixtures.")
    parser.add_argument("--sustained", action="store_true", help="Run the longer synthetic dialogue fixtures.")
    parser.add_argument("--full-length", action="store_true", help="Run two paced synthetic sessions.")
    parser.add_argument("--responsive", action="store_true", help="Run responsive simulated-user dialogue reacting to HERO.")
    args = parser.parse_args()
    fixtures = FULL_LENGTH if args.full_length else SUSTAINED if args.sustained else FIXTURES
    if (args.sustained or args.full_length) and args.scenario:
        parser.error("Use an offset to select these fixtures.")
    if args.sustained and args.full_length:
        parser.error("Select either sustained or full-length fixtures.")
    if args.offset < 0 or args.offset >= len(fixtures) or args.count < 1:
        parser.error("Select a positive count and a valid fixture offset.")
    selected = (tuple(fixture for fixture in fixtures if fixture[0] in args.scenario)
                if args.scenario else fixtures[args.offset:args.offset + args.count])
    with TemporaryDirectory() as temporary:
        directory = Path(temporary)
        synthesize(selected, directory)
        for _ in range(args.repeat):
            asyncio.run(run_batch(selected, directory, pace_seconds=42 if args.full_length else 0, responsive=args.responsive))


def _responsive_user_turn(persona_name: str, roar: str, history: list[dict], turn_num: int, max_turns: int = 6) -> str:
    """Generate a natural, persona-consistent simulated user reply to HERO's latest message."""
    import os
    from google import genai
    from google.genai import types
    if turn_num >= max_turns - 1:
        return "Thank you, that gives me a clear small step for this week. Let's wrap up."
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return "That resonates. How would you suggest I start small this week?"
    model = os.getenv("GEMINI_TEXT_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
    transcript_text = "\n".join(f"{h['role'].upper()}: {h['text']}" for h in history[-8:])
    with genai.Client(api_key=key, http_options={"api_version": "v1beta"}) as client:
        resp = client.models.generate_content(
            model=model,
            contents=(
                f"You are {persona_name}, a real user in a voice conversation with HERO. "
                f"Your 2027 dream (Roar): {roar}. "
                "Respond naturally in 1-2 short spoken sentences to HERO's latest reply. "
                "Do not volunteer checklist keywords. Be genuine, grounded, and concise.\n\n"
                + transcript_text
            ),
            config=types.GenerateContentConfig(temperature=0.7),
        )
    return (resp.text or "").strip() or "That makes sense. What should my first small step be?"
