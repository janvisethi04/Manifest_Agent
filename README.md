# Hero — Manifest 2027 (Speech-to-Speech Voice Companion)

A real-time, human-like Speech-to-Speech manifestation companion powered by **Gemini Live API** (`google-genai`) and **FastAPI WebSockets**.

## Features

- **Private vision preview:** The browser that completed the reflection can see a vision board based on the calendar and conversation. Protected photos and verified-email preview delivery are separately configurable.
- **Native Speech-to-Speech:** Bidirectional audio (16kHz PCM mic -> Gemini Live -> 24kHz PCM voice) with interruption support.
- **Voice + Text Hybrid:** Speak naturally or type in **English or Hinglish** anytime during the call.
- **Voice or typed entry:** Enter an email, record, type, or skip calendar reflections, then share the Roar before Hero joins. A typed Roar starts with the microphone off. The journey belongs to the browser that started it, and audio replays stay in the current tab.
- **2026 -> 2027 Bridge:** Connects real past moments and a future you can picture. Hero follows your pace, and you can wrap up whenever you like.

## Run Locally
1. Copy `.env.example` to `.env` and set `GEMINI_API_KEY` (automatically falls back to `../Manifest_2027-main/.env` if present).
2. Activate `.venv` and start the server:
   ```powershell
   .\.venv\Scripts\uvicorn.exe server:app --host 127.0.0.1 --port 8000
   ```
3. Open `http://127.0.0.1:8000` and enter an email to begin. If needed, configure `GEMINI_TRANSCRIPTION_MODEL` separately from `GEMINI_LIVE_MODEL`.

### Staging integrations

The user journey serves a browser-owned preview. The editable Miro integration requires a private board and confirms the sharing policy before posting content and again before returning its link. Recipient access verification is a release gate for connecting Miro publishing to the journey.

For an isolated staging environment, configure `MANIFEST_PROFILE_DIR` and `MANIFEST_STATE_DB` on a protected persistent disk before enabling `MANIFEST_BOARD_WORKER`. Use one app process. Enable `MANIFEST_BOARD_PHOTOS` to exercise separate photographic assets. GPT Image is the initial primary with `OPENAI_API_KEY`, and Gemini Image can serve as fallback. Individual photo failures are surfaced with the other content intact.

Verified email delivery requires an HTTPS `MANIFEST_PUBLIC_ORIGIN`, a verified `MANIFEST_EMAIL_FROM`, a scoped `RESEND_API_KEY`, and `RESEND_WEBHOOK_SECRET` for `/api/delivery/resend-webhook`. Set `MANIFEST_DELIVER_PRIVATE_PREVIEW=1` only in a controlled environment after provisioning and checking these dependencies. The recipient opens the preview in the originating browser.

See [production readiness](PRODUCTION_READINESS.md) for remaining release gates, tests, and threat modelling.
