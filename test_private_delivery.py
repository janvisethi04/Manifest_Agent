"""Regression coverage for private previews, jobs, and signed email delivery."""

import asyncio
import base64
from datetime import datetime, timezone
import hmac
import json
from pathlib import Path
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
