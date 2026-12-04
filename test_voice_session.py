import asyncio
import unittest
from threading import Event
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from google.genai import errors, types

import server


class LiveSession:
    def __init__(self):
        self.prompts = []
        self.responses = asyncio.Queue()

    async def send_client_content(self, *, turns, turn_complete):
        self.prompts.append(turns.parts[0].text)
        self.responses.put_nowait(types.LiveServerMessage(
            server_content=types.LiveServerContent(
                model_turn=types.Content(parts=[types.Part(
                    inline_data=types.Blob(data=b"\x01\x00", mime_type="audio/pcm;rate=24000"),
                )]),
                output_transcription=types.Transcription(text=" I heard you."),
                turn_complete=True,
            ),
        ))

    async def receive(self):
        response = await self.responses.get()
        if isinstance(response, Exception):
            raise response
        yield response


class VoiceRecoveryTests(unittest.TestCase):
    def test_inactivity_resumes_the_same_call_and_keeps_the_transcript(self):
        first = LiveSession()
        resumed = LiveSession()
        first_context = AsyncMock()
        resumed_context = AsyncMock()

        async def open_first(*args):
            return first_context, first, "gemini-3.8-live"

        async def open_resume(*args, **kwargs):
            self.assertEqual(args[1].session_resumption.handle, "resume-token")
            self.assertEqual(kwargs["models"], ["gemini-3.8-live"])
            return resumed_context, resumed, "gemini-3.8-live"

        attempts = iter((open_first, open_resume))

        async def open_next(*args, **kwargs):
            return await next(attempts)(*args, **kwargs)

        open_session = AsyncMock(side_effect=open_next)
        saved = Event()
        with (
            patch.object(server, "GEMINI_API_KEY", "test-key"),
            patch.object(server, "open_live_session", open_session),
            patch.object(server, "save_session_and_summarize", side_effect=lambda *args: saved.set()) as save,
            TestClient(server.app) as client,
        ):
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config"})
                self.assertEqual(ws.receive_json()["type"], "ready")
                self.assertEqual(ws.receive_json()["role"], "hero")
                self.assertEqual(ws.receive_bytes(), b"\x01\x00")
                self.assertEqual(ws.receive_json()["type"], "turn_complete")

                async def disconnect_upstream():
                    first.responses.put_nowait(types.LiveServerMessage(
                        session_resumption_update=types.LiveServerSessionResumptionUpdate(
                            resumable=True, new_handle="resume-token",
                        ),
                    ))
                    first.responses.put_nowait(errors.APIError(
                        1008, "Session closed due to client inactivity.", None,
                    ))

                client.portal.call(disconnect_upstream)
                self.assertEqual(ws.receive_json()["type"], "voice_idle")
                ws.send_bytes(bytes(1280))
                ws.send_json({"type": "text", "text": "I am back now."})
                self.assertEqual(ws.receive_json()["type"], "voice_reconnecting")
                self.assertEqual(ws.receive_json()["type"], "voice_resumed")
                self.assertEqual(ws.receive_json()["role"], "hero")
                self.assertEqual(ws.receive_bytes(), b"\x01\x00")
                self.assertEqual(ws.receive_json()["type"], "turn_complete")
                ws.send_json({"type": "end"})
                self.assertEqual(ws.receive()["type"], "websocket.close")
                self.assertTrue(saved.wait(2))
                first_context.__aexit__.assert_awaited_once()

            self.assertEqual(len(first.prompts), 1)
            self.assertEqual(resumed.prompts, ["I am back now."])
            resumed_context.__aexit__.assert_awaited_once()
            save.assert_called_once()
            self.assertIn({"role": "user", "text": "I am back now."}, save.call_args.args[2])
