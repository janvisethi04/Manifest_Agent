"""Regression coverage for private previews, jobs, and signed email delivery."""

import asyncio
import base64
from contextlib import closing
from datetime import datetime, timezone
import hmac
import json
from pathlib import Path
import os
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import board_jobs
import email_verification
import memory
import server
import supabase_storage


class PrivateDeliveryTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.secret = b"mock-webhook-secret"
        self.enterContext(patch.dict("os.environ", {
            "MANIFEST_STATE_DB": str(root / "state.sqlite"),
            "MANIFEST_PROFILE_DIR": str(root / "profiles"),
            "MANIFEST_BOARD_WORKER": "1",
            "MANIFEST_DELIVER_PRIVATE_PREVIEW": "1",
            "MANIFEST_PUBLIC_ORIGIN": "https://testserver",
            "MANIFEST_EMAIL_FROM": "Manifest <hello@example.test>",
            "RESEND_API_KEY": "test-only",
            "RESEND_WEBHOOK_SECRET": "whsec_" + base64.b64encode(self.secret).decode(),
        }))
        self.client = TestClient(server.app, base_url="https://testserver")
        self.client.post("/api/journey", json={"email": "owner@example.test"}).raise_for_status()
        self.profile = server.browser_profile(self.client.cookies.get("hero_journey"))[0]
        self.call = str(uuid4())

    def verify(self):
        with patch.object(email_verification, "send_email", return_value=str(uuid4())) as send:
            self.client.post("/api/journey/email-verification").raise_for_status()
            token = send.call_args.args[2].rsplit("#verify=", 1)[1]
        other = TestClient(server.app, base_url="https://testserver")
        other.post("/api/journey", json={"email": "owner@example.test"}).raise_for_status()
        self.assertEqual(other.post("/api/journey/email-verification/confirm", json={"token": token}).status_code, 422)
        self.client.post("/api/journey/email-verification/confirm", json={"token": token}).raise_for_status()
        self.assertEqual(self.client.post("/api/journey/email-verification/confirm", json={"token": token}).status_code, 422)
        return other

    def test_board_and_assets_are_browser_owned_even_with_same_email(self):
        other = self.verify()
        board_jobs.enqueue(self.profile, self.call)
        board_jobs.enqueue(self.profile, self.call)
        job = board_jobs.claim_job()
        self.assertIsNone(board_jobs.claim_job())
        board_jobs.finish_board(job, {"board_data": {"title": "Private vision"}}, {"scene": (b"fixture", "image/png")})
        job_url = "/api/board/jobs/" + self.call
        photo_url = job_url + "/photos/scene"
        self.assertEqual(self.client.get(job_url).json()["board_data"]["title"], "Private vision")
        self.assertEqual(self.client.get(photo_url).content, b"fixture")
        self.assertEqual(other.get(job_url).status_code, 404)
        self.assertEqual(other.get(photo_url).status_code, 404)
        self.assertEqual(TestClient(server.app).get(job_url).status_code, 401)

    def test_worker_uses_persisted_turns_and_waits_for_verification(self):
        memory.save_voice_progress(self.profile, self.call, 1, [
            {"role": "user", "text": "My dream is to build an AI company where people feel heard."},
        ], completed=True)
        board_jobs.enqueue(self.profile, self.call)
        job = board_jobs.claim_job()
        with patch.object(server, "GEMINI_API_KEY", ""), patch.dict("os.environ", {"MANIFEST_BOARD_PHOTOS": "0"}):
            asyncio.run(server.process_board_job(job))
        provider_id = str(uuid4())
        with patch.object(email_verification, "send_email", return_value=provider_id) as send:
            mail = board_jobs.claim_job(mail=True)
            server.process_board_delivery(mail)
            send.assert_not_called()
        self.verify()
        with patch.object(board_jobs.time, "time", return_value=time.time() + 61):
            mail = board_jobs.claim_job(mail=True)
        with patch.object(email_verification, "send_email", return_value=provider_id) as send:
            server.process_board_delivery(mail)
            self.assertIn("/?board=" + self.call, send.call_args.args[2])
            self.assertNotIn("miro.com", send.call_args.args[2])
            self.assertIn("/coach/", send.call_args.args[2])
            self.assertNotIn("theconverseai.com", send.call_args.args[2])
        self.assertEqual(board_jobs.read(self.profile, self.call)["delivery_status"], "submitted")
        self.assertIsNone(board_jobs.claim_job(mail=True))

        path = "/api/delivery/resend-webhook"
        raw = json.dumps({"type": "email.delivered", "created_at": datetime.now(timezone.utc).isoformat(),
                          "data": {"email_id": provider_id}}).encode()
        timestamp = str(int(time.time()))
        signature = base64.b64encode(hmac.digest(self.secret, f"evt-1.{timestamp}.".encode() + raw, "sha256")).decode()
        headers = {"svix-id": "evt-1", "svix-timestamp": timestamp, "svix-signature": "v1," + signature}
        self.assertEqual(self.client.post(path, content=raw + b" ", headers=headers).status_code, 400)
        self.assertEqual(self.client.post(path, content=raw, headers=headers).status_code, 204)
        self.assertEqual(self.client.post(path, content=raw, headers=headers).status_code, 204)
        self.assertEqual(board_jobs.read(self.profile, self.call)["delivery_status"], "delivered")
        self.assertEqual(self.client.post("/api/board/jobs/" + self.call + "/resend").status_code, 409)

    def test_recovered_job_ignores_a_stale_claim_and_withholds_privacy_hold(self):
        board_jobs.enqueue(self.profile, self.call)
        interrupted = board_jobs.claim_job()
        with patch.object(board_jobs.time, "time", return_value=time.time() + 601):
            recovered = board_jobs.claim_job()
        board_jobs.finish_board(interrupted, {"board_data": {"title": "Stale"}})
        self.assertEqual(board_jobs.read(self.profile, self.call)["status"], "working")
        board_jobs.finish_board(recovered, {"board_data": {"generation_mode": "privacy_hold"}})
        self.assertEqual(board_jobs.read(self.profile, self.call)["delivery_status"], "withheld")
        self.assertIsNone(board_jobs.claim_job(mail=True))

    def test_browser_writes_reject_foreign_origin_for_the_signed_in_owner(self):
        for origin in ("https://unrelated.example", "null"):
            with self.subTest(origin=origin):
                response = self.client.put("/api/journey/notes/roar_2027/text",
                                           json={"text": "Foreign-origin reflection."}, headers={"Origin": origin})
                self.assertEqual(response.status_code, 403)
        response = self.client.delete("/api/journey/notes/q_2027_goal", headers={"Origin": "https://testserver"})
        self.assertEqual(response.status_code, 200)

    def test_sync_preview_is_withheld_if_owner_context_changes_during_generation(self):
        memory.save_voice_progress(self.profile, self.call, 1, [{"role": "user", "text": "I want to paint."}], completed=True)

        async def generate(*args, **kwargs):
            memory.save_journey_note(self.profile, "roar_2027", "Do not include painting on my board.", typed=True)
            return {"board_data": {"title": "Private stale content"}}

        with patch.dict("os.environ", {"MANIFEST_BOARD_WORKER": "0"}), patch.object(
            server, "generate_board", side_effect=generate
        ):
            response = self.client.post("/api/board/generate", json={"call_id": self.call})
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("Private stale content", response.text)
        self.assertIsNone(memory.load_user_memory(self.profile)["board_data"])

    def test_preview_uses_the_completed_server_transcript_with_worker_disabled(self):
        trusted = [{"role": "user", "text": "I want to teach pottery."}]
        memory.save_voice_progress(self.profile, self.call, 1, trusted, completed=True)
        memory.save_voice_progress(self.profile, self.call, 2, [{"role": "user", "text": "Late checkpoint."}])
        with patch.dict("os.environ", {"MANIFEST_BOARD_WORKER": "0"}), patch.object(
            server, "generate_board", return_value={"board_data": {"title": "My studio"}}
        ) as generate:
            response = self.client.post("/api/board/generate", json={
                "call_id": self.call,
                "transcript": [{"role": "user", "text": "Client-supplied replacement."}],
            })
        response.raise_for_status()
        self.assertEqual(generate.call_args.args[0].transcript, trusted)
        self.assertFalse(generate.call_args.kwargs["allow_miro"])

    def test_changed_context_after_enqueue_is_withheld_before_model_access(self):
        trusted = [{"role": "user", "text": "A photography studio."}]
        memory.save_voice_progress(self.profile, self.call, 1, trusted, completed=True)
        snapshot = server.board_context(memory.load_user_memory(self.profile), self.call)
        board_jobs.enqueue(self.profile, self.call, snapshot)
        memory.save_journey_note(self.profile, "roar_2027", "Correction: a trail cleanup service.", typed=True)
        newer = server.board_context(memory.load_user_memory(self.profile), self.call)
        board_jobs.enqueue(self.profile, self.call, newer)
        self.assertEqual(board_jobs.read_context(self.profile, self.call),
                         (board_jobs.context_revision(snapshot), snapshot))
        self.assertNotIn("email", snapshot)
        with patch.object(server, "generate_board") as generate:
            asyncio.run(server.process_board_job(board_jobs.claim_job()))
        generate.assert_not_called()
        self.assertEqual(board_jobs.read(self.profile, self.call),
                         {"status": "failed", "delivery_status": "withheld"})
        self.assertIsNone(board_jobs.claim_job(mail=True))

    def test_correction_during_synthesis_does_not_cache_or_publish_stale_result(self):
        transcript = [{"role": "user", "text": "I want to teach pottery."}]
        memory.save_voice_progress(self.profile, self.call, 1, transcript, completed=True)
        snapshot = server.board_context(memory.load_user_memory(self.profile), self.call)
        board_jobs.enqueue(self.profile, self.call, snapshot)
        job = board_jobs.claim_job()

        def synthesize(*args):
            memory.save_journey_note(self.profile, "roar_2027", "Please leave pottery off my board.", typed=True)
            return {"generation_mode": "fallback", "movie_scene": "Teaching pottery."}

        with patch.object(server, "extract_manifestation_board", side_effect=synthesize), patch.object(
            server, "generate_board_photos"
        ) as photos:
            asyncio.run(server.process_board_job(job))
        self.assertIsNone(memory.load_user_memory(self.profile)["board_data"])
        self.assertEqual(board_jobs.read(self.profile, self.call),
                         {"status": "failed", "delivery_status": "withheld"})
        photos.assert_not_called()

    def test_privacy_change_while_preparing_images_withholds_the_result(self):
        transcript = [{"role": "user", "text": "I want to teach pottery."}]
        memory.save_voice_progress(self.profile, self.call, 1, transcript, completed=True)
        snapshot = server.board_context(memory.load_user_memory(self.profile), self.call)
        board_jobs.enqueue(self.profile, self.call, snapshot)

        def prepare_images(*args):
            memory.save_journey_note(self.profile, "roar_2027", "Please leave pottery off my board.", typed=True)
            return {"scene": (b"obsolete", "image/png")}, {}

        with patch.dict("os.environ", {"MANIFEST_BOARD_PHOTOS": "1"}), patch.object(
            server, "extract_manifestation_board",
            return_value={"generation_mode": "fallback", "movie_scene": "Teaching pottery."},
        ), patch.object(server, "generate_board_photos", side_effect=prepare_images) as photos:
            asyncio.run(server.process_board_job(board_jobs.claim_job()))
        photos.assert_called_once()
        self.assertEqual(board_jobs.read(self.profile, self.call),
                         {"status": "failed", "delivery_status": "withheld"})
        self.assertEqual(self.client.get(f"/api/board/jobs/{self.call}/photos/scene").status_code, 404)
        self.assertIsNone(board_jobs.claim_job(mail=True))

    def test_updated_reflection_withholds_ready_preview_and_photo(self):
        trusted = [{"role": "user", "text": "A photography studio."}]
        memory.save_voice_progress(self.profile, self.call, 1, trusted, completed=True)
        snapshot = server.board_context(memory.load_user_memory(self.profile), self.call)
        board_jobs.enqueue(self.profile, self.call, snapshot)
        board_jobs.finish_board(board_jobs.claim_job(), {
            "board_data": {"title": "Photography"},
            "context_revision": board_jobs.context_revision(snapshot),
        }, {"scene": (b"fixture", "image/png")})
        path = "/api/board/jobs/" + self.call
        self.assertEqual(self.client.get(path + "/photos/scene").status_code, 200)
        memory.save_journey_note(self.profile, "roar_2027", "Please keep the studio private.", typed=True)
        self.assertEqual(self.client.get(path).json(), {"status": "failed", "delivery_status": "withheld"})
        self.assertEqual(self.client.get(path + "/photos/scene").status_code, 404)
        self.verify()
        with patch.object(email_verification, "send_email") as send:
            server.process_board_delivery(board_jobs.claim_job(mail=True))
        send.assert_not_called()

    def test_sqlite_backup_preserves_pending_jobs_verification_and_provider_receipt(self):
        self.verify()
        pending = str(uuid4())
        context = server.board_context(memory.load_user_memory(self.profile), self.call)
        board_jobs.enqueue(self.profile, self.call, context)
        board_jobs.finish_board(board_jobs.claim_job(), {"board_data": {"title": "My studio"}})
        provider_id = str(uuid4())
        board_jobs.finish_mail(board_jobs.claim_job(mail=True), provider_id)
        board_jobs.record_mail_event("backup-event", provider_id, "email.delivered", "2026-12-08T12:00:00+00:00")
        board_jobs.enqueue(self.profile, pending, context)
        original = Path(os.environ["MANIFEST_STATE_DB"])
        restored = original.with_name("restore.sqlite")
        with closing(sqlite3.connect(original)) as source, closing(sqlite3.connect(restored)) as target:
            source.backup(target)
        with patch.dict("os.environ", {"MANIFEST_STATE_DB": str(restored)}):
            self.assertEqual(board_jobs.read(self.profile, self.call)["delivery_status"], "delivered")
            self.assertEqual(board_jobs.read_context(self.profile, pending)[1], context)
            self.assertEqual(board_jobs.claim_job()["call_id"], pending)
            self.assertIsNone(board_jobs.claim_job(mail=True))
            self.assertTrue(email_verification.verified(self.profile, "owner@example.test"))

    def test_delivery_is_withheld_when_participant_was_deleted_from_admin_dashboard(self):
        """A participant/session deleted from Manifest_Agent_Dashboard (Supabase) after the
        local board_jobs row already finished must never still receive the delayed 7-day
        surprise email — the mail worker has to check Supabase before every send, not just once
        at enqueue time, since the deletion can happen any time in that 7-day window."""
        self.verify()
        board_jobs.enqueue(self.profile, self.call)
        board_jobs.finish_board(board_jobs.claim_job(), {"board_data": {"title": "Private vision"}})
        mail = board_jobs.claim_job(mail=True)
        with patch.object(supabase_storage, "session_deleted", return_value=True) as deleted, \
             patch.object(email_verification, "send_email") as send:
            server.process_board_delivery(mail)
            deleted.assert_called_once_with(self.call)
            send.assert_not_called()
        self.assertEqual(board_jobs.read(self.profile, self.call)["delivery_status"], "withheld")
        self.assertIsNone(board_jobs.claim_job(mail=True))

    def test_delivery_proceeds_normally_when_participant_still_exists(self):
        """Control case for the above: a session Supabase still knows about must keep sending
        normally, so the new deleted-participant check can't accidentally withhold everyone."""
        self.verify()
        board_jobs.enqueue(self.profile, self.call)
        board_jobs.finish_board(board_jobs.claim_job(), {"board_data": {"title": "Private vision"}})
        mail = board_jobs.claim_job(mail=True)
        provider_id = str(uuid4())
        with patch.object(supabase_storage, "session_deleted", return_value=False), \
             patch.object(email_verification, "send_email", return_value=provider_id) as send:
            server.process_board_delivery(mail)
            send.assert_called_once()
        self.assertEqual(board_jobs.read(self.profile, self.call)["delivery_status"], "submitted")
