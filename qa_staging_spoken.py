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

from websockets.asyncio.client import connect

from qa_staging_hero import BASE, ORIGIN, SCENARIOS, prepare, read_turn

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
)
FIXTURES = SPECIAL + tuple(
    (name, dream, first, "Can you reflect the direction I shared in one sentence?")
    for name, dream, first in SCENARIOS if first
)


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


async def spoken_reply(socket, file):
    with wave.open(str(file), "rb") as wav:
        if wav.getparams()[:3] != (1, 2, 16000):
            raise ValueError("Expected 16 kHz mono PCM16")
        clip = wav.readframes(wav.getnframes())
    clip_finished = None

    async def send():
        nonlocal clip_finished
        for offset in range(0, len(clip), 3200):
            await socket.send(clip[offset:offset + 3200])
            await asyncio.sleep(0.1)
        clip_finished = time.monotonic()
        await socket.send('{"type":"audio_stream_end"}')

    user, hero = [], []
    first_frame = None
    sending = asyncio.create_task(send())
    try:
        async with asyncio.timeout(35):
            while True:
                payload = await socket.recv()
                if isinstance(payload, bytes):
                    first_frame = first_frame if first_frame is not None else time.monotonic()
                    continue
                event = json.loads(payload)
                if event["type"] == "ping":
                    await socket.send('{"type":"pong"}')
                elif event["type"] == "error":
                    raise RuntimeError(event.get("message", "Voice provider returned an error"))
                elif event["type"] in {"transcript", "replace_user_transcript"}:
                    chunks = user if event["role"] == "user" else hero
                    if event["type"] == "replace_user_transcript":
                        chunks.clear()
                    chunks.append(event["text"])
                elif event["type"] == "turn_complete" and hero and first_frame:
                    await sending
                    return {
                        "recognized": "".join(user).strip(), "reply": "".join(hero).strip(),
                        "first_frame_from_final_audio_ms": round((first_frame - clip_finished) * 1000),
                    }
    finally:
        if not sending.done():
            sending.cancel()
        await asyncio.gather(sending, return_exceptions=True)


async def run_case(index, fixture, directory):
    name, dream, *turns = fixture
    client = await asyncio.to_thread(prepare, {"roar_2027": dream})
    record_roar = 2 <= index <= 4
    if record_roar:
        response = await asyncio.to_thread(
            client.put, BASE + "/api/journey/notes/roar_2027",
            data=(directory / f"{index}-0.wav").read_bytes(), headers={"Content-Type": "audio/wav"}, timeout=45,
        )
        response.raise_for_status()
    call_id = str(uuid4())
    results = []
    async with connect(ORIGIN, origin=BASE, open_timeout=16,
                       additional_headers={"Cookie": "hero_journey=" + client.cookies["hero_journey"]}) as socket:
        await socket.send(json.dumps({"type": "config", "call_id": call_id, "attempt": 1}))
        opened = await read_turn(socket, time.monotonic())
        for turn, original in enumerate(turns, start=1):
            result = await spoken_reply(socket, directory / f"{index}-{turn}.wav")
            results.append({"fixture": original, **result})
        await socket.send(json.dumps({"type": "end"}))
    record = {"scenario": name, "recorded_roar": record_roar, "opening": opened["hero"], "turns": results}
    if name in {"Spoken goal correction", "Spoken privacy"}:
        preview = await asyncio.to_thread(
            client.post, BASE + "/api/board/generate", json={"call_id": call_id}, timeout=60,
        )
        preview.raise_for_status()
        board = preview.json().get("board_data", {})
        if name == "Spoken goal correction":
            record["board_used_correction"] = bool(re.search("AI education|education platform", board.get("movie_scene", ""), re.I))
            record["reply_used_correction"] = bool(re.search("education|student|learn", results[-1]["reply"], re.I))
            record["verified_resources"] = [resource["id"] for resource in board.get("recommendations", [])]
        else:
            record["publication_held"] = board.get("generation_mode") == "privacy_hold"
    return record


async def run_batch(fixtures, directory):
    cap = asyncio.Semaphore(2)

    async def one(index, fixture):
        async with cap:
            try:
                record = await run_case(index, fixture, directory)
            except Exception as exc:
                record = {"scenario": fixture[0], "error": type(exc).__name__, "detail": str(exc)}
            print(json.dumps(record, ensure_ascii=True), flush=True)

    await asyncio.gather(*(one(index, fixture) for index, fixture in enumerate(fixtures)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0, help="Start at this fixture index.")
    args = parser.parse_args()
    if args.offset < 0 or args.offset >= len(FIXTURES) or args.count < 1:
        parser.error("Select a positive count and a valid fixture offset.")
    selected = FIXTURES[args.offset:args.offset + args.count]
    with TemporaryDirectory() as temporary:
        directory = Path(temporary)
        synthesize(selected, directory)
        asyncio.run(run_batch(selected, directory))
