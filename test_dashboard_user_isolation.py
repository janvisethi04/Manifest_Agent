"""Regression coverage: two different users who share the same first name must never see each
other's Voice Coach dashboard, board, or Past Sessions, whether they log in via OTP or the
/coach/{token} magic link."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import board_jobs
import dashboard_auth
import dashboard_otp
import memory
import server


class DashboardUserIsolationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict("os.environ", {
            "MANIFEST_STATE_DB": str(root / "state.sqlite"),
            "MANIFEST_PROFILE_DIR": str(root / "profiles"),
            "MANIFEST_BOARD_WORKER": "1",
            "MANIFEST_PUBLIC_ORIGIN": "https://testserver",
        }))
        self.client = TestClient(server.app, base_url="https://testserver")

    def _make_profile(self, email: str, name: str, affirmation: str) -> str:
        profile_id = "visit_" + dashboard_auth._digest(email)
        memory.save_onboarding_profile(email, name, {}, profile_id=profile_id)
        memory.save_board_result(profile_id, {"affirmation": affirmation}, None)
        return profile_id

    def test_otp_login_never_crosses_users_with_the_same_first_name(self):
        pid1 = self._make_profile("user1@a.com", "Janvi", "USER1 SECRET BOARD")
        pid2 = self._make_profile("user2@b.com", "Janvi", "USER2 SECRET BOARD")
        self.assertNotEqual(pid1, pid2)

        captured = {}

        def fake_send_email(to, subject, body, key, **kw):
            captured[to] = body
            return "fake-provider-id"

        with patch.object(dashboard_otp, "send_email", fake_send_email):
            self.assertTrue(dashboard_otp.request_login_code("user1@a.com", "1.1.1.1"))
            self.assertTrue(dashboard_otp.request_login_code("user2@b.com", "2.2.2.2"))

        import re
        code1 = re.search(r"code is (\d{6})", captured["user1@a.com"]).group(1)
        code2 = re.search(r"code is (\d{6})", captured["user2@b.com"]).group(1)

        client1 = TestClient(server.app, base_url="https://testserver")
        client2 = TestClient(server.app, base_url="https://testserver")

        resp1 = client1.post("/api/dashboard/login/verify", json={"email": "user1@a.com", "code": code1})
        resp2 = client2.post("/api/dashboard/login/verify", json={"email": "user2@b.com", "code": code2})
        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(resp2.status_code, 200)

        # Each session's cookie must only ever resolve to its own profile.
        me1 = client1.get("/api/dashboard/me")
        me2 = client2.get("/api/dashboard/me")
        self.assertEqual(me1.json()["board_data"]["affirmation"], "USER1 SECRET BOARD")
        self.assertEqual(me2.json()["board_data"]["affirmation"], "USER2 SECRET BOARD")
        self.assertEqual(me1.headers.get("cache-control"), "no-store")

        # A code issued to one email must never unlock the other email's account.
        cross = TestClient(server.app, base_url="https://testserver")
        cross_resp = cross.post("/api/dashboard/login/verify", json={"email": "user2@b.com", "code": code1})
        self.assertEqual(cross_resp.status_code, 401)

    def test_coach_link_sessions_stay_scoped_per_profile_even_with_same_slug(self):
        pid1 = self._make_profile("user3@a.com", "Janvi", "USER3 SECRET BOARD")
        pid2 = self._make_profile("user4@b.com", "Janvi", "USER4 SECRET BOARD")

        token1 = dashboard_auth.issue_dashboard_token(pid1)
        token2 = dashboard_auth.issue_dashboard_token(pid2)

        client1 = TestClient(server.app, base_url="https://testserver", follow_redirects=False)
        client2 = TestClient(server.app, base_url="https://testserver", follow_redirects=False)
        resp1 = client1.get(f"/coach/{token1}")
        resp2 = client2.get(f"/coach/{token2}")
        self.assertEqual(resp1.headers["location"], "/sanctuary/janvi")
        self.assertEqual(resp2.headers["location"], "/sanctuary/janvi")  # same cosmetic slug, different cookies

        me1 = client1.get("/api/dashboard/me")
        me2 = client2.get("/api/dashboard/me")
        self.assertEqual(me1.json()["board_data"]["affirmation"], "USER3 SECRET BOARD")
        self.assertEqual(me2.json()["board_data"]["affirmation"], "USER4 SECRET BOARD")

    def test_logging_in_again_on_the_same_browser_overwrites_the_previous_session(self):
        pid1 = self._make_profile("user5@a.com", "Janvi", "USER5 SECRET BOARD")
        pid2 = self._make_profile("user6@b.com", "Janvi", "USER6 SECRET BOARD")

        shared_browser = TestClient(server.app, base_url="https://testserver")
        captured = {}

        def fake_send_email(to, subject, body, key, **kw):
            captured[to] = body
            return "fake-provider-id"

        import re
        with patch.object(dashboard_otp, "send_email", fake_send_email):
            dashboard_otp.request_login_code("user5@a.com", "1.1.1.1")
        code5 = re.search(r"code is (\d{6})", captured["user5@a.com"]).group(1)
        shared_browser.post("/api/dashboard/login/verify", json={"email": "user5@a.com", "code": code5})
        self.assertEqual(shared_browser.get("/api/dashboard/me").json()["board_data"]["affirmation"], "USER5 SECRET BOARD")

        with patch.object(dashboard_otp, "send_email", fake_send_email):
            dashboard_otp.request_login_code("user6@b.com", "2.2.2.2")
        code6 = re.search(r"code is (\d{6})", captured["user6@b.com"]).group(1)
        shared_browser.post("/api/dashboard/login/verify", json={"email": "user6@b.com", "code": code6})
        # Same TestClient (shared cookie jar) logging in as a second user must now see ONLY the
        # second user's board — the first user's session must not linger.
        self.assertEqual(shared_browser.get("/api/dashboard/me").json()["board_data"]["affirmation"], "USER6 SECRET BOARD")


if __name__ == "__main__":
    unittest.main()
