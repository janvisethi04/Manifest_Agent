# Manifest 2027 implementation and release gates

Execution baseline verified on 8 December 2026. Render reported `48858d5299005c2b4341ec7b3d0118a5541a5461` at the start of the execution batch. The dedicated pre-migration tag is `manifest-2027-pre-nextjs`. The earlier rollback tag, `manifest-2027-pre-production-hardening`, still points to `98cd1d7aa6b87bc5135face51357d20f23667cec`. GitHub keeps two branches, `main` and `staging`. Commit and push ongoing implementation work directly to `staging`. Use separate commits and isolated test runs for independent validation. Changes to `main` require separate authorization. Production release remains gated.

## Evidence status

| State | Scope |
| --- | --- |
| Existing verified functionality | Legacy staging email entry, recording or typing calendar answers, skip, Roar, live HERO and a browser-owned private preview. The new baseline regression run passed 38 tests. A real Gemini staging correction check retained the corrected board, returned HTTP 401 to anonymous preview access and exposed no Miro link. |
| Implemented with local evidence | The staging repository contains the strict TypeScript App Router static export candidate. Chrome fixture tests passed on legacy, candidate and legacy again. The HERO changes distinguish interrupted assistant output from completed conversation evidence. The delivery changes capture versioned inputs and withhold stale previews, assets and sends. The legacy frontend remains the hosted entry point. |
| Implemented but awaiting real integration checks | Durable jobs, GPT Image/Gemini adapters, email challenges, outbox and signed webhook handling. Hosted staging has board jobs and preview delivery disabled. The Next.js candidate still needs real-device Safari and same-origin deployment checks against the frozen FastAPI revision. |
| Planned implementation | Active-session semantic memory and playback confirmation, evidence-scored support, server-configurable closure, authenticated cross-device recovery, complete provider publishing and delivery state transitions, editorial asset benchmarks and full security, recovery and load validation. |
| External dependencies | Isolated Miro workspace plan, scoped publisher and controlled recipient/unrelated accounts. Resend sender/domain, isolated image-provider credentials, protected storage, launch concurrency, production owner, maximum speech grace and cutoff policy, and approved Character Economics, partner, Voice Coach and Daily Practice specs. |
| Mandatory release blockers | Effective private Miro viewer permission and real delivery evidence. Real mobile parity. Confirmed cross-device ownership, production security and recovery. Actual service destinations, load and performance acceptance, and explicit production authorization after staging acceptance. |

## First execution checkpoint

- Miro documentation confirms an explicit `viewer` grant and provider-generated invitation email. The real workspace tier, inherited rights and invitation timing require a controlled test. Validate complete content and privacy before issuing an invitation. Verify actual access as publisher, viewer and unrelated accounts, including a forwarded link, mutation denial, cross-device opening and revocation. Keep public sharing off and require a private recipient-specific viewer grant. The authenticated app preview remains a distinct surface. [Miro share API](https://developers.miro.com/reference/share-board-1) and [private boards](https://help.miro.com/hc/en-us/articles/360011114519-Public-boards-vs-private-boards).
- Render Chrome smoke from a single workstation measured LCP at 1.204 s desktop and 0.836 s in mobile emulation. One synthetic live goal-correction reply returned its first audio frame at 1.218 s and the private fallback preview in 1.172 s. These are single observations. The audio timing ends at frame receipt and the board timing ends at preview readiness.
- The local Chrome parity fixture ran legacy → Next.js → legacy against the same mocked API/WebSocket messages. Browser recorder/playback, save retry, skip, reload, typed answer/edit, typed Roar and gated HERO handoff passed in each run. The Roar screenshot matched pixel-for-pixel. The two sampled calendar views showed small raster differences. Presenter release parity still requires the real same-origin FastAPI/Gemini route, authentication and caching checks, and real mobile devices.
- For isolated migration comparisons, pin the FastAPI backend to `manifest-2027-pre-nextjs` and compare both frontends against that same revision. Serve the static export and legacy alternative through the same public origin as the pinned FastAPI API and WebSocket routes. Record cookie, CORS/CSRF, email redirect, no-store, reconnect and real Safari evidence before cutover.
- The frontend rollback rehearsal was local. The delivery branch makes an additive snapshot-table change. Its local SQLite backup/restore test preserved a pending job, its snapshot, verification state and a submitted provider ID with a delivered event. Before a deployed backend rollback, pause worker claims and new external sends, capture a consistent protected SQLite and profile backup, preserve jobs, provider identifiers, verification state and event records, and reconcile ambiguous operations before resuming. Real provider recovery and a production-like restore rehearsal are still required.
- Checkpoint validation totals are 38 Python regression tests on the frozen staging source, 40 on the isolated HERO branch, and 41 on the delivery branch. The candidate passed the Next.js production export and strict TypeScript check. Interrupted-output regressions exercise mock Gemini events. Active-session semantic update behaviour and actual browser playback acknowledgements remain open.

## Approved journey contract

Email Entry → Quiet Reflection → Calendar → Goethe Quote → Reverse Timeline → user-completed Roar → future-perspective HERO → Time Compression → approved Character Economics → Builder and Dreamer → evidence-based support → personalized Mirror Card → Voice Coach, Recommendations and Daily Practice → premium photorealistic board → private recipient-specific view-only Miro access → verified email delivery. Preserve accessibility, reduced motion, typed entry, calendar skip, transcript access, early exit and partial conversation handling. Enable business destinations after approval and operational verification.

## Second batch checkpoint

| Change | Evidence and remaining verification |
| --- | --- |
| Server-owned HERO timer (`e1b3ff1`) | The owner profile stores the call deadline and the once-only wrap claim. Default duration remains nine minutes with a 35-second wrap window. A mocked reconnect test verifies the original deadline and server expiry. This retains the existing hard-stop behaviour while the production grace and hard-cutoff policy awaits approval. |
| Transcript evidence (`bab8bfe`) | Corrections, goals, help requests, privacy exclusions, suggestions and possible repeated priming intents now have source-turn references. A regression test covers paraphrased name questions, a correction and excluding interrupted suggestions. Intent matching remains bounded and rule-based. Real active-session semantic prevention and live context-update validation remain open. |
| Typed React priming email (`ab7b5fc`) | The candidate renders and submits the email entry via React and a typed same-origin API client. The legacy runtime owns the current page transition, calendar, Roar and call. The original HTML remains recoverable. Local production export and Chrome fixtures pass the email failure/retry and full existing flow in both frontends. Real Safari and hosted Next.js authentication parity remain open. |
| Browser audio instrumentation (`2a31f69`) | Opt-in `?voiceMetrics=1` emits local events using the AudioWorklet's rendered frames and the browser output timestamp. The two local synthetic text-to-audio fixtures reported 57 ms for legacy and 60 ms for the Next.js candidate. Their WebSocket and audio response were mocked. These single samples exercise the measurement path. Captured mic RMS is a voiced-block/onset estimate. Real audible voice and barge-in percentiles, device calibration and recorded speech quality remain open. |

The combined local suite passed 45 tests before deployment. For the spoken release matrix, start with at least 20 diverse multi-turn scenarios, 200 first-audio-output measurements, 100 interruption measurements, 20 long Roar recordings and 30 reconnect/recovery checks. Label the input/output clocks, device and failure counts, and adjust sampling based on observed variability.

The timing change adds a field to existing profile JSON; the original client remains compatible with the fallback browser timer on older servers. To roll back application code on staging, revert the second-batch commits without resetting branch history. Use the pre-migration checkpoint for the legacy frontend. Preserve current profiles, job state and provider identifiers throughout recovery.

## Requirement traceability

| Requirement | Implementation | Evidence or release gate |
| --- | --- | --- |
| Future-perspective HERO | `prompts.py` grounds the possible future in priming and Roar, and removes the forced bridge. | Prompt and voice regressions. Human evaluation of continuity, uncertainty, and naturalness on staging is required. |
| Natural conversation, corrections and memory | `conversation_context.py`, `memory.py` and `server.py` checkpoint trusted server turns and observe skips, corrections, privacy, and ordered concepts. | Mock reconnect, interruption recovery and profile tests. Semantic repeat prevention remains prompt-based. Concept tracking detects phrases and can miss paraphrases. Evaluate relevance, continuity, usefulness, emotional appropriateness, naturalness and ordered concepts on real spoken sessions. Question-ending frequency is diagnostic. |
| Emotional and contextual understanding | `prompts.py` uses expressed evidence and explicit uncertainty. No audio traits determine ambition, psychological state or eligibility. | Emotional interpretation remains conversational. An evidence-scored recommendation rubric and approval of any consented audio signal are still needed. |
| Approved partners and verified recommendations | `resource_catalog.json`, `recommendations.py` and the board UI provide a versioned initial public catalog with timestamps, sources and starting steps. | Four primary-source public listings reviewed. Coverage is limited to current tags and catalog. Ethos, Flowing Indian, Qubit and Converse AI content awaits approval. |
| Personalized board and images | `miro_board.py` synthesizes objects that the publisher can maintain. `board_images.py` validates independent assets and uses GPT Image with Gemini fallback. Photos are opt-in for previews. | Mocked Miro publication and image tests. Validate narrative evidence, image relevance, personal appearance safeguards, per-asset regeneration and both providers on synthetic dreams before fixing the production default. |
| Private Miro viewer access | `miro_board.py` verifies private sharing policy. `server.py` and `dashboard_capture.py` remove public sharing from the user journey. | Verify publisher maintenance, effective recipient viewer-only access, denial for unrelated and anonymous accounts, forwarded-link handling, inherited access, invitation timing, mutation denial and revocation. Audit legacy boards under authorized maintenance. Keep delivery gated on these checks. |
| Verified email, cross-device access and durable delivery | `email_verification.py`, `board_jobs.py`, `server.py` and the UI support one-use ownership challenges, protected preview retrieval, expiring job leases, an idempotent outbox, signature verification and bounded resend. | Local tests use a mock provider. Build and verify secure cross-device identity recovery. Validate real Resend sender DNS, webhook events, bounce/complaint handling and recovery. The current preview links require the originating browser. |
| Performance and reliability | Input and transport bounds, independent provider work for board/photos and email, cached synthesis, timeouts, interruption support. | Representative staging measurements and provider cost budgets remain open. See the target table below. |
| Production security | Origin and ownership checks, audience-bound verification, signed events, bounded image and audio checks, fixed provider destinations, sensitive output redaction. | Run dependency and application review. Establish storage encryption, abuse limits across instances, retention, deletion, incident procedures and encrypted backup/restore. No production release until critical and high findings are addressed. |
| Voice Coach and Daily Practice | UI exposes unavailable states without external links or official claims. | Requires approved specifications, consent and actual service destinations, including the approved Character Economics language. The three-door experience remains incomplete. |
| Staging, browsers and realistic scenarios | `qa_staging_hero.py`, `qa_staging_interruption.py`, local Python regressions and Chrome smoke. | Janvi and 20 synthetic live staging walkthroughs completed. The scripted batch used typed inputs producing live voice replies. One additional recording exercised spoken interruption. Unclear audio, real provider fault injection, broader browser/device coverage, and launch/2× peak remain open. |

## Reproducible local verification

```text
python -m unittest test_miro_board test_voice_session test_private_delivery
```

The 38 local Python regressions cover existing voice and board flows, ownership and photo isolation, verification, a simulated lost worker, signed delivery events, explicit requests in recommendations, and authoritative board input. Browser smoke covered the email gate, calendar back/next and skip, keyboard and microphone choices, recorder replay, retries, and the handoff to HERO. This used one local Chrome installation at both viewport sizes and mocked upstream responses.

On Render staging, all 20 synthetic scenarios and the separate Janvi rerun returned live spoken responses. The sessions covered technical and nontechnical dreams, uncertainty, Hinglish, skipped prompts, a short reply and an early exit. Janvi’s rerun used an explicitly hypothetical 2027 opening and a concrete suggestion about expressing ideas through her existing habit. The privacy fixture held the board. The three board checks returned no public Miro link and denied anonymous access with HTTP 401. Durable jobs, photos and delivery are disabled on this hosted staging service pending configuration. The batch used at most two simultaneous sessions. Of 21 replies after a user turn, five ended with a question (24%), a diagnostic observation. Real multi-turn speech acceptance, semantic question deduplication and reliable concept order remain open.

The staging checks can be reproduced with synthetic data:

```text
python qa_staging_hero.py
python qa_staging_hero.py --batch
python qa_staging_interruption.py <synthetic-16k-mono-pcm.wav>
```

## Performance release targets

| Metric | Target | Representative evidence |
| --- | --- | --- |
| First audible voice response | p50 ≤ 1 s and p95 ≤ 2.5 s | Staging received the first WebSocket audio frame at p50 1.14 s and p95 1.39 s across 21 typed replies. The median proxy exceeds the target. This measures network receipt before playback. |
| Barge-in cancellation | p95 ≤ 250 ms | One synthetic spoken interruption yielded a server cancellation signal 640 ms after clip transmission began. The transcript came through. Audible cancellation p95 remains unverified. |
| Initial LCP | p75 ≤ 2.5 s | One Chrome sample per viewport on staging, 2.11 s desktop and 1.91 s mobile emulation. Representative p75 remains unverified. |
| INP and CLS | INP p75 ≤ 200 ms and CLS p75 ≤ 0.1 | Pending representative browser/device samples. |
| Board readiness | p95 ≤ 5 min | One synchronous private preview for Janvi took 12.36 s in model mode. Photo generation, job queue performance and real Miro publishing are still pending. |
| Email submission | ≤ 60 s from access-validated readiness for verified recipients | Pending real sender integration and webhook timestamps. Record the user's 24-hour delivery target separately using confirmed delivery timestamps. |
| Finalized recording loss, unintended duplicate boards or successful emails, and cross-user leakage | Zero in recovery and isolation tests | Targeted fixture coverage exists. Run the full load and fault matrix with real integrations. |

For release measurements, record model/revision, device/browser, connection, cold or warm state, audio fixture and concurrency for each run. Use at least 100 observations per reported p95 condition, with sample counts, timeouts, failure counts and percentile calculation recorded. Capture first audible playback and audible interruption at the browser/audio output boundary. Include complete photo generation and permission verification in the board duration. Track email submission and delivery-webhook time separately. The release quality suite adds at least 20 multi-turn spoken scenarios, proposed clean-audio semantic accuracy of at least 95%, and human naturalness targeting 4.5/5. Record semantic repeats, ignored exclusions, unsupported board claims and ordered concept coverage against known fixtures.

## Threat model and operating limits

- A visitor with the same email address or a known call ID can try to access a board. The app uses the originating browser's high-entropy HTTP-only cookie for ownership and returns no board or photo from a different profile. Ownership recovery across browsers and devices needs its own secured design.
- An external page can try to initiate a cross-origin voice call. The WebSocket checks Origin and a browser-owned Roar. Set the canonical HTTPS origin in deployments and enforce request-size and WebSocket connection limits at the edge.
- Reflection text and model output are untrusted. Provider URLs are fixed, URLs suggested to the user come from a reviewed catalog, and board text is escaped for the display surface. Privacy parsing is conservative for detected ambiguous exclusions but remains pattern-driven. Test multilingual, semantic and indirect prompt-injection and exclusion cases before export.
- A system operator or compromised host can access files or issue provider calls. Run a single app process with encrypted persistent storage and scoped secrets. No checks currently prove disk encryption, backup retention, deletion propagation or restorability. Document the recording purpose/retention and confirm consent flows before launch.
- A forged webhook or queue retry can report false delivery or send duplicates. Signed events have a five-minute window and event-id deduplication. The sender uses idempotency keys per call and resend sequence. Exercise real replay, crash timing, provider idempotency expiry, bounce and complaint handling.
- Previously public Miro boards can remain accessible independently of the new app code. Use the controlled Miro workspace to inventory and revoke legacy public access where authorized.

## Staging configuration and release order

1. Use `.env.example` with isolated provider keys, a protected persistent profile and SQLite volume, and a synthetic test sender and recipient. Leave publishing and delivery disabled until confirmed. SQLite and JSON profiles are currently a single-instance deployment.
2. Configure verification and the preflight webhook with a scoped Resend key, a verified sender and an HTTPS origin. Validate SPF, DKIM, DMARC, delivery, bounce and resend receipts.
3. Configure a controlled Miro workspace and test publisher, invited recipient and unauthenticated access separately. Attach recipient-specific Miro access only after that evidence is recorded.
4. Supply the approved partner and program material and expected peak concurrency. Run the behavioral, performance, browser, access and provider-failure release suite with synthetic data. Record actual results against the table before requesting production authorization.
