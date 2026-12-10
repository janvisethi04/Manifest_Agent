import asyncio
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
from google.genai import errors, types
from starlette.websockets import WebSocketDisconnect

import journey
import memory
import server
from board_consent import chosen_character_name
from qa_staging_spoken import SpokenProbeError, spoken_reply


class SpokenProbeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.fixture = Path(directory) / "synthetic.wav"
        with wave.open(str(self.fixture), "wb") as output:
            output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            output.writeframes(b"\0\0")

    async def test_audio_without_transcript_is_a_reply(self):
        socket = AsyncMock()
        socket.recv.side_effect = [b"\x01\x00", '{"type":"turn_complete"}']
        reply = await spoken_reply(socket, self.fixture, "synthetic-call", 2)
        self.assertEqual(reply["reply"], "")
        self.assertEqual(reply["signals"]["audio_frames"], 1)
        self.assertEqual(reply["signals"]["hero_transcripts"], 0)
        socket.send.assert_any_await('{"type":"audio_stream_end"}')

    async def test_timeout_keeps_phase_and_signal_counts(self):
        socket = AsyncMock()
        socket.recv.side_effect = [b"\x01\x00", TimeoutError()]
        with self.assertRaises(SpokenProbeError) as failure:
            await spoken_reply(socket, self.fixture, "synthetic-call", 3)
        self.assertEqual(failure.exception.phase, "spoken_turn_3")
        self.assertEqual(failure.exception.call_id, "synthetic-call")
        self.assertEqual(failure.exception.observations["audio_frames"], 1)
        self.assertEqual(failure.exception.observations["provider_turn_complete"], 0)


class LiveSession:
    def __init__(self):
        self.prompts = []
        self.content_parts = []
        self.responses = asyncio.Queue()

    async def send_client_content(self, *, turns, turn_complete):
        self.prompts.append(turns.parts[0].text)
        self.content_parts.append([part.text for part in turns.parts])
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
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(memory, "SESSIONS_DIR", Path(directory)))

    def complete_roar(self, client):
        client.post("/api/journey", json={"email": "voice@example.test"}).raise_for_status()
        profile_id = journey.profile_id_for_token(client.cookies[journey.COOKIE])
        memory.save_journey_note(profile_id, "roar_2027", "I want to make a place where people can paint.")

    def test_voice_waits_for_roar_and_does_not_load_a_profile_by_email(self):
        with TestClient(server.app) as owner, TestClient(server.app) as other:
            with self.assertRaises(WebSocketDisconnect):
                with owner.websocket_connect("/ws/voice"):
                    pass
            self.complete_roar(owner)
            self.assertEqual(other.get("/api/journey").status_code, 401)
            self.assertEqual(other.get("/api/user/voice@example.test").status_code, 404)
            other.post("/api/journey", json={"email": "voice@example.test"}).raise_for_status()
            self.assertEqual(other.get("/api/journey").json()["notes"], {})
            self.assertEqual(other.put(
                "/api/journey/notes/roar_2027", content=b"x" * 64, headers={"Content-Type": "audio/webm"},
            ).status_code, 409)
            with self.assertRaises(WebSocketDisconnect):
                with other.websocket_connect("/ws/voice"):
                    pass

    def test_voice_notes_keep_transcripts_and_reject_a_silent_roar(self):
        with TestClient(server.app) as client:
            client.post("/api/journey", json={"email": "voice@example.test"}).raise_for_status()
            for key in journey.PROMPTS - {"roar_2027"}:
                client.delete(f"/api/journey/notes/{key}").raise_for_status()
            with patch.object(journey, "transcribe_note", AsyncMock(side_effect=["", "I teach painting in my studio."])):
                def upload():
                    return client.put("/api/journey/notes/roar_2027", content=b"x" * 64,
                                      headers={"Content-Type": "audio/webm"})
                self.assertEqual(upload().status_code, 422)
                saved = upload().json()
                self.assertTrue(saved["notes"]["roar_2027"])
                self.assertEqual(saved["recorded_answers"], {"roar_2027": "I teach painting in my studio."})
                self.assertEqual(saved["typed_answers"], {})
                self.assertEqual(client.get("/api/journey").json()["recorded_answers"], saved["recorded_answers"])
            profile_id = journey.profile_id_for_token(client.cookies[journey.COOKIE])
            self.assertEqual(memory.load_user_memory(profile_id)["questionnaire"]["roar_2027"],
                             "I teach painting in my studio.")
            edited = client.put("/api/journey/notes/roar_2027/text",
                                json={"text": "I teach watercolors in my studio."}).json()
            self.assertEqual(edited["typed_answers"], {"roar_2027": "I teach watercolors in my studio."})
            self.assertEqual(edited["recorded_answers"], {})

    def test_typed_answers_are_editable_and_can_supply_the_roar(self):
        with TestClient(server.app) as client, TestClient(server.app) as other:
            name_url = "/api/journey/notes/name/text"
            self.assertEqual(other.put(name_url, json={"text": "Maya"}).status_code, 401)
            client.post("/api/journey", json={"email": "typed@example.test"}).raise_for_status()
            self.assertEqual(client.put(name_url, json={"text": "  "}).status_code, 422)
            saved = client.put(name_url, json={"text": " Maya "}).json()
            self.assertEqual(saved["typed_answers"], {"name": "Maya"})
            self.assertEqual(client.get("/api/journey").json()["typed_answers"], {"name": "Maya"})
            recorded = client.put(name_url, json={"text": "My name is Maya.", "from_recording": True}).json()
            self.assertEqual(recorded["recorded_answers"], {"name": "Maya"})
            self.assertEqual(recorded["typed_answers"], {})
            roar_url = "/api/journey/notes/roar_2027/text"
            dream = {"text": "I want to open a community art studio."}
            self.assertEqual(client.put(roar_url, json=dream).status_code, 409)
            for key in journey.PROMPTS - {"name", "roar_2027"}:
                client.delete(f"/api/journey/notes/{key}").raise_for_status()
            saved = client.put(roar_url, json=dream)
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(saved.json()["typed_answers"]["roar_2027"], dream["text"])
            client.delete("/api/journey/notes/name").raise_for_status()
            self.assertNotIn("name", client.get("/api/journey").json()["typed_answers"])

    def test_journey_transcription_uses_backup_after_timeout(self):
        client = MagicMock()
        response = MagicMock(text="My name is Maya.")
        transcription = AsyncMock(side_effect=[asyncio.TimeoutError(), response])
        client.aio.__aenter__.return_value.models.generate_content = transcription
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test", "GEMINI_TRANSCRIPTION_MODEL": "gemini-3.1-flash-lite"}), \
                patch.object(journey.genai, "Client", return_value=client), TestClient(server.app) as browser:
            browser.post("/api/journey", json={"email": "backup@example.test"}).raise_for_status()
            recorded = browser.put("/api/journey/notes/name", content=b"x" * 64,
                                   headers={"Content-Type": "audio/webm"})
        self.assertEqual(recorded.status_code, 200)
        self.assertEqual(recorded.json()["recorded_answers"], {"name": "Maya"})
        self.assertEqual([call.kwargs["model"] for call in transcription.await_args_list],
                         ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"])

    def test_call_wrap_up_sends_one_mirror_prompt_without_recording_it_as_user_speech(self):
        session = LiveSession()
        saved = Event()
        with (
            patch.object(server, "GEMINI_API_KEY", "test-key"),
            patch.object(server, "voice_timing", return_value=(30, 28)),
            patch.object(server, "open_live_session", AsyncMock(return_value=(AsyncMock(), session, "gemini-3.8-live"))),
            patch.object(server, "save_session_and_summarize", side_effect=lambda *args, **kwargs: saved.set()) as save,
            TestClient(server.app) as client,
        ):
            self.complete_roar(client)
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config"})
                self.assertEqual(ws.receive_json()["type"], "ready")
                for command in (None, {"type": "text", "text": "I helped three beginners."}, None):
                    if command:
                        ws.send_json(command)
                    self.assertEqual(ws.receive_json()["role"], "hero")
                    ws.receive_bytes()
                    self.assertEqual(ws.receive_json()["type"], "turn_complete")
                ws.send_json({"type": "wrap_up"})
                ws.send_json({"type": "end"})
                self.assertEqual(ws.receive()["type"], "websocket.close")
                self.assertTrue(saved.wait(2))
        self.assertEqual(session.prompts.count(server.VOICE_WRAP_UP_PROMPT), 1)
        self.assertIn("I want to make a place", session.prompts[0])
        self.assertEqual([t["text"] for t in save.call_args.args[2] if t["role"] == "user"], ["I helped three beginners."])

    def test_server_deadline_survives_browser_reconnect_and_closes_call(self):
        call_id = str(uuid4())
        first, second = LiveSession(), LiveSession()
        open_live = AsyncMock(side_effect=[(None, first, "test-live"), (None, second, "test-live")])
        with (
            patch.object(server, "GEMINI_API_KEY", "test-key"),
            patch.object(server, "voice_timing", return_value=(2, 0)),
            patch.object(server, "open_live_session", open_live),
            patch.object(server, "save_session_and_summarize"),
            TestClient(server.app) as client,
        ):
            self.complete_roar(client)
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config", "call_id": call_id})
                ready = ws.receive_json()
                self.assertTrue(ready["server_timed"])
                ws.receive_json()
                ws.receive_bytes()
                ws.receive_json()
                ws.close(code=1006)
                ws.receive()
            profile_id = journey.profile_id_for_token(client.cookies[journey.COOKIE])
            before = memory.load_user_memory(profile_id)["voice_clocks"][call_id]["deadline"]
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config", "call_id": call_id, "attempt": 2, "resume": True})
                resumed = ws.receive_json()
                self.assertTrue(resumed["resumed"])
                self.assertLessEqual(resumed["remaining_ms"], ready["remaining_ms"])
                self.assertEqual(ws.receive_json(), {"type": "call_expired"})
                self.assertEqual(ws.receive()["type"], "websocket.close")
            stored = memory.load_user_memory(profile_id)
            self.assertEqual(stored["voice_clocks"][call_id]["deadline"], before)
            self.assertTrue(stored["voice_progress"][call_id]["completed"])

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
            patch.object(server, "save_session_and_summarize", side_effect=lambda *args, **kwargs: saved.set()) as save,
            TestClient(server.app) as client,
        ):
            self.complete_roar(client)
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

    def test_abnormal_browser_close_reopens_the_call_with_its_context(self):
        call_id = str(uuid4())
        initial = LiveSession()
        resumed = LiveSession()
        initial_closed = Event()
        saved = Event()
        anchor = "I named the studio Copper Fern."
        history = [{"role": "hero", "text": " I heard you."}, {"role": "user", "text": anchor}]
        open_session = AsyncMock(side_effect=[
            (AsyncMock(), initial, "gemini-3.8-live"),
            (AsyncMock(), resumed, "gemini-3.8-live"),
        ])

        def save_transcript(*args, **kwargs):
            (initial_closed if kwargs["attempt"] == 1 else saved).set()

        with (
            patch.object(server, "GEMINI_API_KEY", "test-key"),
            patch.object(server, "open_live_session", open_session),
            patch.object(server, "save_session_and_summarize", side_effect=save_transcript) as save,
            TestClient(server.app) as client,
        ):
            self.complete_roar(client)
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config", "call_id": call_id})
                self.assertFalse(ws.receive_json()["resumed"])
                self.assertEqual(ws.receive_json()["role"], "hero")
                self.assertEqual(ws.receive_bytes(), b"\x01\x00")
                self.assertEqual(ws.receive_json()["type"], "turn_complete")
                ws.send_json({"type": "text", "text": anchor})
                self.assertEqual(ws.receive_json()["role"], "hero")
                self.assertEqual(ws.receive_bytes(), b"\x01\x00")
                self.assertEqual(ws.receive_json()["type"], "turn_complete")
                ws.close(code=1006)
                ws.receive()
                self.assertTrue(initial_closed.wait(2))

            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({
                    "type": "config", "call_id": call_id, "attempt": 2, "resume": True,
                    "transcript": history, "awaiting_reply": False,
                })
                self.assertTrue(ws.receive_json()["resumed"])
                question = "What did I name it?"
                ws.send_json({"type": "text", "text": question})
                self.assertEqual(ws.receive_json()["role"], "hero")
                self.assertEqual(ws.receive_bytes(), b"\x01\x00")
                self.assertEqual(ws.receive_json()["type"], "turn_complete")
                ws.send_json({"type": "end"})
                self.assertEqual(ws.receive()["type"], "websocket.close")
                self.assertTrue(saved.wait(2))

        self.assertEqual(resumed.prompts, [question])
        self.assertIn(anchor, open_session.await_args.args[1].system_instruction.parts[-1].text)
        self.assertIn(anchor, save.call_args.args[2][1]["text"])
        self.assertEqual(save.call_args.kwargs, {"call_id": call_id, "attempt": 2})

    def test_resume_keeps_unanswered_user_turn_once_and_keeps_deadline(self):
        sent_without_reply = Event()
        anchor = "My corrected plan is a beginner pottery class."

        class StalledReplySession(LiveSession):
            async def send_client_content(self, *, turns, turn_complete):
                if turns.parts[0].text == anchor:
                    sent_without_reply.set()
                    return
                await super().send_client_content(turns=turns, turn_complete=turn_complete)

        resumed = LiveSession()
        open_session = AsyncMock(side_effect=[
            (None, StalledReplySession(), "gemini-3.8-live"),
            (None, resumed, "gemini-3.8-live"),
        ])
        call_id = str(uuid4())
        with TestClient(server.app) as client, patch.object(server, "GEMINI_API_KEY", "test-key"), patch.object(
            server, "open_live_session", open_session
        ), patch.object(server, "save_session_and_summarize"):
            self.complete_roar(client)
            profile_id = journey.profile_id_for_token(client.cookies[journey.COOKIE])
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config", "call_id": call_id})
                ws.receive_json()
                deadline = memory.load_user_memory(profile_id)["voice_clocks"][call_id]["deadline"]
                ws.receive_json()
                ws.receive_bytes()
                ws.receive_json()
                ws.send_json({"type": "text", "text": anchor})
                self.assertTrue(sent_without_reply.wait(2))
                ws.close(code=1000)
                ws.receive()
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config", "call_id": call_id, "attempt": 2, "resume": True, "awaiting_reply": True})
                self.assertTrue(ws.receive_json()["resumed"])
                self.assertEqual(ws.receive_json()["role"], "hero")
                ws.receive_bytes()
                self.assertEqual(ws.receive_json()["type"], "turn_complete")
                ws.send_json({"type": "end"})
                self.assertEqual(ws.receive()["type"], "websocket.close")
            profile = memory.load_user_memory(profile_id)
            self.assertEqual(profile["voice_clocks"][call_id]["deadline"], deadline)
            history = profile["voice_progress"][call_id]["transcript"]
            self.assertEqual([turn["text"] for turn in history if turn["role"] == "user"], [anchor])
        self.assertEqual(len(resumed.prompts), 1)
        self.assertIn("Please respond to what I last said", resumed.prompts[0])
        self.assertIn(anchor, open_session.await_args.args[1].system_instruction.parts[-1].text)

    def test_latest_reconnect_transcript_supersedes_a_late_disconnected_save(self):
        original = [{"role": "hero", "text": "Hello."}, {"role": "user", "text": "Copper Fern."}]
        final = [*original, {"role": "hero", "text": "You chose Copper Fern."}]
        with TemporaryDirectory() as directory, patch.object(memory, "SESSIONS_DIR", Path(directory)):
            memory.save_session_and_summarize("", "test@example.com", original, call_id="call", attempt=1)
            memory.save_session_and_summarize("", "test@example.com", final, call_id="call", attempt=2)
            memory.save_session_and_summarize("", "test@example.com", original, call_id="call", attempt=1)
            sessions = memory.load_user_memory("test@example.com")["sessions"]

        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["transcript"], final)

    def test_interrupted_hero_reply_is_excluded_from_reconnect_and_concept_evidence(self):
        interrupted = {"role": "hero", "text": "Time Compression. What about Path Maker?", "interrupted": True}
        history = [interrupted, {"role": "user", "text": "That works."}]
        self.assertEqual(server.restore_voice_history(history), history[1:])
        self.assertEqual(server.conversation_context({}, history)["concepts_observed_in_order"], [])
        self.assertEqual(chosen_character_name(history), "")
        config = server.with_voice_history(server.build_live_config(), history)
        self.assertNotIn("Path Maker", config.system_instruction.parts[-1].text)

    def test_context_links_corrected_goals_and_covered_question_intents_to_source_turns(self):
        history = [
            {"role": "user", "text": "Actually, I want to offer pottery lessons. Can you help me start?"},
            {"role": "hero", "text": "What name do you go by? You could start with one class."},
            {"role": "hero", "text": "You might try a second option.", "interrupted": True},
            {"role": "user", "text": "Don't include my old address in the board."},
        ]
        evidence = server.conversation_context({"name": False}, history)["turn_evidence"]
        self.assertEqual([(item["kind"], item["turn"]) for item in evidence], [
            ("correction", 0), ("goal", 0), ("help_requested", 0),
            ("possible_repeated_intent", 1), ("suggestion_offered", 1), ("privacy", 3),
        ])

    def test_active_typed_turn_reuses_latest_correction_without_reconnecting(self):
        session = LiveSession()
        opener = AsyncMock(return_value=(None, session, "test-live"))
        with TestClient(server.app) as client, patch.object(server, "GEMINI_API_KEY", "test-key"), patch.object(
            server, "open_live_session", opener
        ), patch.object(server, "save_session_and_summarize"):
            self.complete_roar(client)
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config"})
                self.assertEqual(ws.receive_json()["type"], "ready")
                for text in (None, "Actually, I want to teach pottery.", "Can we make that practical?", "What would come next?"):
                    if text:
                        ws.send_json({"type": "text", "text": text})
                    ws.receive_json()
                    ws.receive_bytes()
                    self.assertEqual(ws.receive_json()["type"], "turn_complete")
                ws.send_json({"type": "end"})
                self.assertEqual(ws.receive()["type"], "websocket.close")
        self.assertEqual(opener.await_count, 1)
        self.assertIn("Actually, I want to teach pottery.", session.content_parts[2][1])
        self.assertEqual(len(session.content_parts[3]), 1)

    def test_live_context_keeps_latest_support_choice_and_only_drained_offers(self):
        turns = [
            {"role": "user", "text": "I need a mentor."},
            {"role": "hero", "text": "You could speak to a local mentor."},
            {"role": "user", "text": "I no longer need a mentor."},
            {"role": "hero", "text": "You could try one session.", "playback": "drained"},
            {"role": "user", "text": "July ke baare mein baat nahi karni."},
        ]
        context = server.live_text_context({}, turns)
        self.assertEqual(context["offers_already_made"], ["You could try one session."])
        self.assertEqual(context["declined_topics"], ["July ke baare mein baat nahi karni."])
        self.assertEqual(context["latest_support_decision"], "I no longer need a mentor.")
        self.assertTrue(server.needs_spoken_context_refresh(turns[2]["text"]))
        self.assertTrue(server.needs_spoken_context_refresh(turns[-1]["text"]))
        turns.append({"role": "user", "text": "I would like ongoing help."})
        self.assertEqual(server.live_text_context({}, turns)["latest_support_decision"], "I would like ongoing help.")

    def test_spoken_correction_queues_context_on_same_live_session_without_triggering_a_turn(self):
        received = Event()

        class SpokenSession(LiveSession):
            async def send_client_content(self, *, turns, turn_complete):
                if turn_complete:
                    await super().send_client_content(turns=turns, turn_complete=turn_complete)
                else:
                    self.content_parts.append([part.text for part in turns.parts])
                    received.set()

            async def send_realtime_input(self, **kwargs):
                self.responses.put_nowait(types.LiveServerMessage(server_content=types.LiveServerContent(
                    input_transcription=types.Transcription(text="Actually, I want to build an AI education platform."),
                    output_transcription=types.Transcription(text="I hear the change."),
                    turn_complete=True,
                )))

        session = SpokenSession()
        opener = AsyncMock(return_value=(None, session, "gemini-3.8-live"))
        with TestClient(server.app) as client, patch.object(server, "GEMINI_API_KEY", "test-key"), patch.object(
            server, "open_live_session", opener
        ), patch.object(server, "save_session_and_summarize"):
            self.complete_roar(client)
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config"})
                ws.receive_json()
                ws.receive_json()
                ws.receive_bytes()
                ws.receive_json()
                ws.send_bytes(b"\x01\x00")
                self.assertEqual(ws.receive_json()["role"], "user")
                self.assertEqual(ws.receive_json()["role"], "hero")
                self.assertEqual(ws.receive_json()["type"], "turn_complete")
                self.assertTrue(received.wait(2))
                ws.send_json({"type": "end"})
                self.assertEqual(ws.receive()["type"], "websocket.close")
        self.assertEqual(opener.await_count, 1)
        self.assertEqual(len(session.prompts), 1)
        self.assertIn("AI education platform", session.content_parts[-1][0])

    def test_opt_in_voice_timing_orders_transport_milestones(self):
        class TimedSession(LiveSession):
            async def send_realtime_input(self, **kwargs):
                if kwargs.get("audio_stream_end"):
                    self.responses.put_nowait(types.LiveServerMessage(
                        server_content=types.LiveServerContent(
                            input_transcription=types.Transcription(text="Private synthetic evidence."),
                            model_turn=types.Content(parts=[types.Part(
                                inline_data=types.Blob(data=b"\x01\x00", mime_type="audio/pcm;rate=24000"),
                            )]),
                            turn_complete=True,
                        ),
                    ))

        session = TimedSession()
        with TestClient(server.app) as client, patch.object(server, "GEMINI_API_KEY", "test-key"), patch.object(
            server, "open_live_session", AsyncMock(return_value=(None, session, "gemini-3.8-live"))
        ), patch.object(server, "save_session_and_summarize"):
            self.complete_roar(client)
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config", "response_timing": True})
                ws.receive_json()
                ws.receive_json()
                ws.receive_bytes()
                opening = ws.receive_json()["response_timing"]
                self.assertNotIn("first_browser_audio", opening)
                ws.send_bytes(b"\x01\x00")
                ws.send_json({"type": "audio_stream_end"})
                self.assertEqual(ws.receive_json()["role"], "user")
                ws.receive_bytes()
                timing = ws.receive_json()["response_timing"]
                self.assertTrue(all(type(value) is int for value in timing.values()))
                ordered = [timing[key] for key in (
                    "browser_stream_end", "provider_stream_end_send", "first_provider_input_transcript",
                    "first_provider_audio_received", "first_browser_audio_send_return", "provider_turn_complete",
                )]
                self.assertEqual(ordered, sorted(ordered))
                ws.send_json({"type": "end"})
                self.assertEqual(ws.receive()["type"], "websocket.close")

    def test_product_objective_observations_distinguish_introduction_and_user_engagement(self):
        history = [
            {"role": "hero", "text": "Time Compression might help you test a small lesson first.", "playback": "drained"},
            {"role": "user", "text": "What I care about is teaching one person first."},
            {"role": "hero", "text": "Character Economics could come up here.", "interrupted": True},
            {"role": "hero", "text": "The builder and dreamer can work together."},
        ]
        roadmap = server.conversation_context({"roar_2027": True}, history, completed=True)["roadmap_objectives"]
        self.assertEqual(roadmap["understand_2027_dream"]["status"], "engaged")
        self.assertEqual(roadmap["time_compression"],
                         {"status": "introduced", "turn": 0, "delivery": "browser_output_drained"})
        self.assertEqual(roadmap["character_economics"]["status"], "not_addressed")
        self.assertEqual(roadmap["builder_and_dreamer"]["status"], "not_addressed")

    def test_provider_setup_timeout_ends_the_loading_state(self):
        async def stalled(*args):
            await asyncio.Event().wait()

        with (
            patch.object(server, "GEMINI_API_KEY", "test-key"),
            patch.object(server, "VOICE_CONNECT_TIMEOUT_SECONDS", 0.05),
            patch.object(server, "open_live_session", side_effect=stalled),
            TestClient(server.app) as client,
        ):
            self.complete_roar(client)
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config"})
                error = ws.receive_json()
                self.assertEqual(error["type"], "error")
                self.assertIn("took too long", error["message"])
                self.assertEqual(ws.receive()["type"], "websocket.close")

    def test_browser_playback_receipt_annotates_only_the_matching_completed_turn(self):
        call_id = str(uuid4())
        session = LiveSession()
        opener = AsyncMock(return_value=(None, session, "test-live"))
        with TestClient(server.app) as client, patch.object(server, "GEMINI_API_KEY", "test-key"), patch.object(
            server, "open_live_session", opener
        ), patch.object(server, "save_session_and_summarize"):
            self.complete_roar(client)
            with client.websocket_connect("/ws/voice") as ws:
                ws.send_json({"type": "config", "call_id": call_id})
                ws.receive_json()
                ws.receive_json()
                ws.receive_bytes()
                first = ws.receive_json()["playback_turn_id"]
                ws.send_json({"type": "playback_drained", "turn_id": "wrong-turn"})
                ws.send_json({"type": "text", "text": "Could I start with a Saturday class?"})
                ws.receive_json()
                ws.receive_bytes()
                second = ws.receive_json()["playback_turn_id"]
                self.assertNotEqual(first, second)
                ws.send_json({"type": "playback_drained", "turn_id": first})
                ws.send_json({"type": "playback_drained", "turn_id": second})
                ws.send_json({"type": "end"})
                self.assertEqual(ws.receive()["type"], "websocket.close")
            profile_id = journey.profile_id_for_token(client.cookies[journey.COOKIE])
            turns = memory.load_user_memory(profile_id)["voice_progress"][call_id]["transcript"]
            self.assertNotIn("playback", turns[0])
            self.assertEqual(turns[-1]["playback"], "drained")

    def test_provider_interruption_marks_incomplete_transcript_before_saving(self):
        class InterruptedSession(LiveSession):
            async def send_client_content(self, *, turns, turn_complete):
                if turns.parts[0].text != "Try an interrupted reply.":
                    return await super().send_client_content(turns=turns, turn_complete=turn_complete)
                self.responses.put_nowait(types.LiveServerMessage(
                    server_content=types.LiveServerContent(
                        output_transcription=types.Transcription(text="An unfinished idea."),
                    ),
                ))
                self.responses.put_nowait(types.LiveServerMessage(
                    server_content=types.LiveServerContent(interrupted=True),
                ))

        call_id = str(uuid4())
        provider = InterruptedSession()
        with TestClient(server.app) as client, patch.object(server, "GEMINI_API_KEY", "fake-key"):
            self.complete_roar(client)
            profile_id = journey.profile_id_for_token(client.cookies[journey.COOKIE])
            with patch.object(server, "open_live_session", AsyncMock(return_value=(None, provider, "test-live"))):
                with client.websocket_connect("/ws/voice") as socket:
                    socket.send_json({"type": "config", "call_id": call_id})
                    self.assertEqual(socket.receive_json()["type"], "ready")
                    socket.receive_json()
                    socket.receive_bytes()
                    socket.receive_json()
                    socket.send_json({"type": "text", "text": "Try an interrupted reply."})
                    self.assertEqual(socket.receive_json()["text"], "An unfinished idea.")
                    self.assertEqual(socket.receive_json()["type"], "interrupted")
                    socket.send_json({"type": "end"})
                    self.assertEqual(socket.receive()["type"], "websocket.close")
                saved = memory.load_user_memory(profile_id)["voice_progress"][call_id]
                self.assertTrue(saved["transcript"][-1]["interrupted"])
                self.assertEqual(saved["transcript"][-1]["text"], "An unfinished idea.")
