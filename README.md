# Hero — Manifest 2027 (Speech-to-Speech Voice Companion)

A real-time, human-like Speech-to-Speech manifestation companion powered by **Gemini Live API** (`google-genai`) and **FastAPI WebSockets**.

## Features

- **Editable Miro vision board:** After the call, Hero turns the questionnaire and conversation into a lavender Miro frame with an affirmation, editable goal cards, a generated vision-scene image, and an illustrated future-self avatar.
- **Native Speech-to-Speech:** Low-latency bidirectional audio (16kHz PCM mic -> Gemini Live -> 24kHz PCM voice) with instant barge-in interruption.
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

### Miro publishing

Set `MIRO_ACCESS_TOKEN` with the Miro `boards:write` scope in the server environment. Hero uses the existing `GEMINI_API_KEY` for the two images. The Gemini project must have access to the image model, which defaults to `gemini-3.1-flash-image`. Set `GEMINI_IMAGE_MODEL` to override it with a compatible Gemini image model.

If the image model has no available quota or fails, Hero draws the scene and fictional avatar locally as PNGs, using the goal theme and explicitly mentioned outfit colors. This fallback uses no image-generation quota. The editable cards remain available if an image still cannot be published. The app shows a preview if Miro publishing fails.
