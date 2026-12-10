import os
import unittest
from unittest.mock import patch

import gemini_fallback


class _StatusError(Exception):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


class GeminiFallbackTests(unittest.TestCase):
    def setUp(self) -> None:
        gemini_fallback.clear_health()

    def tearDown(self) -> None:
        gemini_fallback.clear_health()

    def test_model_level_fallback_on_404_and_429_model_quota(self):
        calls = []

        def fake_call(api_key: str, model: str):
            calls.append((api_key, model))
            if model == "gemini-3.1-flash-lite":
                raise _StatusError("Model not found", 404)
            if model == "gemini-2.5-flash":
                raise _StatusError("Resource exhausted for model", 429)
            return {"ok": True, "model": model}

        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "primary-key",
                "GEMINI_TEXT_MODELS": "gemini-3.1-flash-lite,gemini-2.5-flash,gemini-2.5-flash-lite",
            },
            clear=False,
        ):
            res, meta = gemini_fallback.run_with_gemini_fallback("text", fake_call, max_retries_per_model=0)

        self.assertEqual(res["model"], "gemini-2.5-flash-lite")
        self.assertEqual(meta["key_slot"], "primary")
        self.assertFalse(gemini_fallback.is_healthy("text", "gemini-3.1-flash-lite"))
        self.assertFalse(gemini_fallback.is_healthy("text", "gemini-2.5-flash"))

    def test_secondary_key_used_on_auth_failure(self):
        calls = []

        def fake_call(api_key: str, model: str):
            calls.append((api_key, model))
            if api_key == "bad-primary":
                raise _StatusError("API key not valid", 401)
            return "ok"

        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "bad-primary",
                "GEMINI_API_KEY_SECONDARY": "good-secondary",
                "GEMINI_TEXT_MODELS": "gemini-3.1-flash-lite",
            },
            clear=False,
        ):
            res, meta = gemini_fallback.run_with_gemini_fallback("text", fake_call, max_retries_per_model=0)

        self.assertEqual(res, "ok")
        self.assertEqual(meta["key_slot"], "secondary")
        self.assertEqual(calls, [("bad-primary", "gemini-3.1-flash-lite"), ("good-secondary", "gemini-3.1-flash-lite")])

    def test_billing_exhausted_does_not_bypass_with_secondary_key(self):
        calls = []

        def fake_call(api_key: str, model: str):
            calls.append((api_key, model))
            raise _StatusError("Insufficient billing credits", 429)

        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "primary-key",
                "GEMINI_API_KEY_SECONDARY": "secondary-key",
                "GEMINI_TEXT_MODELS": "gemini-3.1-flash-lite,gemini-2.5-flash",
            },
            clear=False,
        ):
            with self.assertRaises(_StatusError):
                gemini_fallback.run_with_gemini_fallback("text", fake_call, max_retries_per_model=1)

        self.assertEqual(len(calls), 1)

    def test_staging_fault_injection_triggers_fallback(self):
        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "primary-key",
                "GEMINI_IMAGE_MODELS": "gemini-2.5-flash-image,gemini-3.1-flash-image",
                "MANIFEST_FAULT_INJECT_GEMINI": "image:gemini-2.5-flash-image:503",
                "TESTING": "1",
            },
            clear=False,
        ):
            res, meta = gemini_fallback.run_with_gemini_fallback(
                "image",
                lambda _k, m: f"img:{m}",
                max_retries_per_model=0,
            )

        self.assertEqual(res, "img:gemini-3.1-flash-image")
        self.assertEqual(meta["model"], "gemini-3.1-flash-image")


if __name__ == "__main__":
    unittest.main()
