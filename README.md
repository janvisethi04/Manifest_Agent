# Hero — Manifest 2027 (Speech-to-Speech Voice Companion)

A real-time, human-like Speech-to-Speech manifestation companion powered by **Gemini Live API** (`google-genai`) and **FastAPI WebSockets**.

## Features
- **Native Speech-to-Speech:** Low-latency bidirectional audio (16kHz PCM mic -> Gemini Live -> 24kHz PCM voice) with instant barge-in interruption.
- **Voice + Text Hybrid:** Speak naturally or type in **English or Hinglish** anytime during the call.
- **2026 -> 2027 Bridge:** Guides you through real past proof, a lived-in 2027 movie scene, a grounded future identity, and a warm mirror + 15-day continuity close—without stiff forms or preachy lectures.

## Run Locally
1. Copy `.env.example` to `.env` and set `GEMINI_API_KEY` (automatically falls back to `../Manifest_2027-main/.env` if present).
2. Activate `.venv` and start the server:
   ```powershell
   .\.venv\Scripts\uvicorn.exe server:app --host 127.0.0.1 --port 8000
   ```
3. Open `http://127.0.0.1:8000` in your browser and click **Start Call**.
