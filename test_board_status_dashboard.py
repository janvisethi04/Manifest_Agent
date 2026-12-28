"""Regression coverage: /api/dashboard/me must only report board_status="preparing" while a
board job is genuinely queued/working, and must never surface a placeholder dashboard (fake
"Version X" board, empty daily practice/recommendations) when the job failed, was withheld, or
never existed."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import board_jobs
import dashboard_auth
import memory
import server


class BoardStatusDashboardTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {
            "MANIFEST_STATE_DB": str(root / "state.sqlite"),
            "MANIFEST_PROFILE_DIR": str(root / "profiles"),
            "MANIFEST_BOARD_WORKER": "1",
            "MANIFEST_PUBLIC_ORIGIN": "https://testserver",
        }))
        self.client = TestClient(server.app, base_url="https://testserver")

    def _make_profile(self, email: str, name: str) -> str:
        profile_id = "visit_" + dashboard_auth._digest(email)
        memory.save_onboarding_profile(email, name, {}, profile_id=profile_id)
        return profile_id

    def _login(self, profile_id: str):
        token = dashboard_auth.issue_dashboard_token(profile_id)
        resp = self.client.get(f"/coach/{token}", follow_redirects=False)
        self.assertIn(resp.status_code, (302, 307))
        return self.client

    def test_queued_job_reports_preparing(self):
        profile_id = self._make_profile("queued@test.local", "Queued")
        board_jobs.enqueue(profile_id, "call-queued")
        client = self._login(profile_id)
        data = client.get("/api/dashboard/me").json()
        self.assertEqual(data["board_status"], "preparing")
        self.assertEqual(data["daily_practice"], [])

    def test_working_job_reports_preparing(self):
        profile_id = self._make_profile("working@test.local", "Working")
        board_jobs.enqueue(profile_id, "call-working")
        board_jobs.claim_job()  # moves state to "working"
        client = self._login(profile_id)
        data = client.get("/api/dashboard/me").json()
        self.assertEqual(data["board_status"], "preparing")

    def test_failed_job_does_not_show_preparing_or_placeholder_board(self):
        profile_id = self._make_profile("failed@test.local", "Failed")
        board_jobs.enqueue(profile_id, "call-failed")
        job = board_jobs.claim_job()
        board_jobs.fail_job(job, terminal=True)
        client = self._login(profile_id)
        data = client.get("/api/dashboard/me").json()
        self.assertEqual(data["board_status"], "none")
        self.assertEqual(data["daily_practice"], [])
        self.assertEqual(data["boards"], [])

    def test_withheld_job_does_not_show_preparing_or_placeholder_board(self):
        profile_id = self._make_profile("withheld@test.local", "Withheld")
        board_jobs.enqueue(profile_id, "call-withheld")
        job = board_jobs.claim_job()
        board_jobs.finish_board(job, {"board_data": {"title": "Private vision"}})
        mail_job = board_jobs.claim_job(mail=True)
        board_jobs.withhold_delivery(mail_job)
        client = self._login(profile_id)
        data = client.get("/api/dashboard/me").json()
        # The board itself did complete (state=ready); withholding only affects the email, so
        # the dashboard should still show the real board, not a fake placeholder.
        self.assertEqual(data["board_status"], "ready")

    def test_missing_board_does_not_show_preparing_or_placeholder_board(self):
        profile_id = self._make_profile("missing@test.local", "Missing")
        client = self._login(profile_id)
        data = client.get("/api/dashboard/me").json()
        self.assertEqual(data["board_status"], "none")
        self.assertEqual(data["daily_practice"], [])
        self.assertEqual(data["boards"], [])

    def test_ready_job_shows_real_board(self):
        profile_id = self._make_profile("ready@test.local", "Ready")
        board_jobs.enqueue(profile_id, "call-ready")
        job = board_jobs.claim_job()
        board_jobs.finish_board(job, {"board_data": {"title": "Real vision", "character_name": "Real"}})
        client = self._login(profile_id)
        data = client.get("/api/dashboard/me").json()
        self.assertEqual(data["board_status"], "ready")
        self.assertEqual(data["board_data"].get("character_name"), "Real")


if __name__ == "__main__":
    unittest.main()
