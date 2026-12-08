"""Use the local synthetic WAV to exercise speech input during playback."""

import asyncio
import argparse
import json
from pathlib import Path
import time
import wave

from websockets.asyncio.client import connect

from qa_staging_hero import BASE, ORIGIN, prepare, read_turn


async def run(audio_path: Path):
    client = await asyncio.to_thread(prepare, {
        "roar_2027": "In 2027 I want to teach weekend pottery classes for beginners in a welcoming studio.",
    })
    with wave.open(str(audio_path), "rb") as recording:
        assert recording.getparams()[:3] == (1, 2, 16000)
        clip = recording.readframes(recording.getnframes())
    async with connect(ORIGIN, origin=BASE, open_timeout=15,
                       additional_headers={"Cookie": "hero_journey=" + client.cookies["hero_journey"]}) as ws:
        await ws.send('{"type":"config","voice":"Aoede"}')
        await read_turn(ws, time.monotonic())
        await ws.send(json.dumps({"type": "text", "text": "Describe the possible pottery studio scene to me."}))
        async with asyncio.timeout(20):
            while not isinstance(await ws.recv(), bytes):
                pass
        onset = time.monotonic()

        async def play_clip():
            for offset in range(0, len(clip), 3200):
                await ws.send(clip[offset:offset + 3200])
                await asyncio.sleep(0.1)
            await ws.send('{"type":"audio_stream_end"}')

        sender = asyncio.create_task(play_clip())
        signal_ms = None
        captured = []
        async with asyncio.timeout(25):
            while True:
                data = await ws.recv()
                if isinstance(data, bytes):
                    continue
                event = json.loads(data)
                if event["type"] == "error":
                    raise RuntimeError(event.get("message", "Voice error"))
                if event["type"] == "ping":
                    await ws.send('{"type":"pong"}')
                if event["type"] == "interrupted":
                    signal_ms = round(1000 * (time.monotonic() - onset))
                if event["type"] == "transcript" and event.get("role") == "user":
                    captured.append(event.get("text", ""))
                if event["type"] == "turn_complete" and captured and sender.done():
                    break
        await sender
        await ws.send('{"type":"end"}')
        print(json.dumps({"interruption_signal_ms_after_clip_start": signal_ms,
                          "speech_received": "".join(captured).strip()}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path, help="Path to a synthetic 16 kHz mono 16-bit WAV fixture.")
    asyncio.run(run(parser.parse_args().audio))
