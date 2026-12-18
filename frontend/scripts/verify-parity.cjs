const assert = require('node:assert/strict');
const { createServer } = require('node:http');
const { mkdir, readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium, firefox } = require('playwright-core');

const frontend = path.resolve(__dirname, '..');
const assets = path.join(frontend, '..', 'static');
const exported = path.join(frontend, 'out');
const mode = process.argv[2];
if (!['legacy', 'next'].includes(mode)) throw Error('Select legacy or next.');
const useFirefox = process.env.MANIFEST_QA_FIREFOX === '1';
const browserLabel = useFirefox ? 'firefox' : process.env.MANIFEST_QA_CHROMIUM ? 'alternate-chromium' : 'chrome';
const snapshots = path.join(frontend, '.parity', mode, browserLabel);
const contentTypes = {
  '.html': 'text/html; charset=utf-8', '.jpg': 'image/jpeg', '.woff2': 'font/woff2',
  '.js': 'application/javascript', '.css': 'text/css', '.txt': 'text/plain',
};
const server = createServer(async (req, res) => {
  try {
    const pathname = decodeURIComponent(new URL(req.url, 'http://127.0.0.1').pathname);
    const isSharedAsset = pathname.startsWith('/static/');
    const root = isSharedAsset || mode === 'legacy' ? assets : exported;
    const relative = pathname === '/' ? 'index.html' : isSharedAsset ? pathname.slice(8) : pathname.slice(1);
    const file = path.resolve(root, relative);
    if (!file.startsWith(root + path.sep)) throw Error('Invalid path');
    const data = await readFile(file);
    res.writeHead(200, { 'Content-Type': contentTypes[path.extname(file)] || 'application/octet-stream' })
      .end(data);
  } catch (_) {
    res.writeHead(404).end();
  }
});

async function run() {
  await mkdir(snapshots, { recursive: true });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = useFirefox ? await firefox.launch({
    firefoxUserPrefs: { 'media.navigator.streams.fake': true, 'media.navigator.permission.disabled': true },
  }) : await chromium.launch({
    channel: process.env.MANIFEST_QA_CHROMIUM ? undefined : 'chrome',
    executablePath: process.env.MANIFEST_QA_CHROMIUM || undefined,
    args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'],
  });
  try {
    const origin = 'http://127.0.0.1:' + server.address().port;
    const page = await browser.newPage({
      viewport: { width: 390, height: 844 }, reducedMotion: 'reduce',
      ...(!useFirefox && { isMobile: true, hasTouch: true, permissions: ['microphone'] }),
    });
    await page.addInitScript(() => {
      const originalCapture = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
      navigator.mediaDevices.getUserMedia = async (constraints) => {
        const stream = await originalCapture(constraints);
        window.fixtureCapture = stream;
        return stream;
      };
    });
    const errors = [];
    const requests = [];
    const legacyScripts = [];
    page.on('request', request => {
      if (new URL(request.url()).pathname === '/journey-runtime.js') legacyScripts.push(request.url());
    });
    const emailSubmissions = [];
    let profile;
    let sockets = 0;
    let failNextNote = true;
    let failNextTyped = false;
    let failNextEmail = true;
    let receivePlayback;
    const playbackReceipt = new Promise(resolve => { receivePlayback = resolve; });
    page.on('pageerror', error => errors.push(error.message));
    const mockJourney = async (route) => {
      const req = route.request();
      const pathname = new URL(req.url()).pathname;
      if (pathname === '/api/journey/draft') {
        profile = { email: '', notes: {}, name: '', typed_answers: {} };
        return route.fulfill({ json: profile });
      }
      if (pathname === '/api/journey') {
        if (req.method() === 'POST') {
          emailSubmissions.push(req.postDataJSON().email);
          if (failNextEmail) {
            failNextEmail = false;
            return route.fulfill({ status: 502, json: {} });
          }
          assert.equal(req.postDataJSON().finish_draft, true);
          profile.email = req.postDataJSON().email;
        }
        return route.fulfill(profile ? { json: profile } : { status: 401, json: {} });
      }
      const parts = pathname.split('/');
      const typed = parts.at(-1) === 'text';
      const key = parts.at(typed ? -2 : -1);
      requests.push([req.method(), key]);
      if (typed) {
        if (failNextTyped) {
          failNextTyped = false;
          return route.fulfill({ status: 502, json: { detail: 'Try saving this answer again.' } });
        }
        const text = req.postDataJSON().text;
        profile.notes[key] = true;
        profile.typed_answers[key] = text;
        if (key === 'name') profile.name = text;
      } else if (req.method() === 'PUT') {
        assert.ok(req.postDataBuffer().length > 64);
        if (failNextNote) {
          failNextNote = false;
          return route.fulfill({ status: 502, json: { detail: 'Try saving again.' } });
        }
        profile.notes[key] = true;
        if (key === 'name') profile.name = 'Maya';
      } else {
        profile.notes[key] = false;
      }
      return route.fulfill({ json: profile });
    };
    const mockVoice = ws => {
      sockets++;
      ws.onMessage(message => {
        if (typeof message !== 'string') return;
        const data = JSON.parse(message);
        if (data.type === 'config') {
          ws.send(JSON.stringify({ type: 'ready' }));
          ws.send(JSON.stringify({ type: 'transcript', role: 'hero', text: 'I heard you say you want to open a studio.' }));
          ws.send(JSON.stringify({ type: 'turn_complete' }));
        }
        if (data.type === 'text' && data.text === 'Playback fixture') {
          const samples = Buffer.alloc(4800 * 2);
          for (let index = 0; index < 4800; index++) {
            samples.writeInt16LE(Math.round(Math.sin(index * Math.PI * 440 / 12000) * 1500), index * 2);
          }
          ws.send(samples);
          ws.send(JSON.stringify({ type: 'turn_complete', playback_turn_id: 'fixture-output' }));
        }
        if (data.type === 'playback_drained') {
          receivePlayback(data.turn_id);
        }
      });
    };
    await page.route('**/api/journey**', mockJourney);
    await page.routeWebSocket('**/ws/voice', mockVoice);
    await page.goto(origin);
    const dialog = page.getByRole('dialog');
    await dialog.waitFor();
    if (mode === 'next') {
      const captured = await page.evaluate(async () => {
        const service = window.manifestVoiceSession;
        const first = service.capture({ audio: true });
        const refusedDuplicate = await service.capture({ audio: true }).then(() => false, () => true);
        const stream = await first;
        service.release(stream);
        return refusedDuplicate && stream.getTracks().every(track => track.readyState === "ended");
      });
      assert.equal(captured, true, "Candidate microphone service must reject a duplicate and release the lease.");
      const canceledCapture = await page.evaluate(async () => {
        const original = navigator.mediaDevices.getUserMedia;
        const stream = await original({ audio: true });
        let grant;
        navigator.mediaDevices.getUserMedia = () => new Promise(resolve => { grant = resolve; });
        const startup = new AbortController();
        const capture = window.manifestVoiceSession.callCapture;
        const opening = capture.open(AudioContext, startup.signal, () => {}, () => {});
        startup.abort();
        capture.close();
        grant(stream);
        try {
          await opening;
          return false;
        } catch (error) {
          return error.name === "AbortError" && stream.getTracks().every(track => track.readyState === "ended");
        } finally {
          navigator.mediaDevices.getUserMedia = original;
        }
      });
      assert.equal(canceledCapture, true, "Canceling live capture must release permission granted after startup ended.");
    }
    await dialog.locator('#emailInput').waitFor();
    assert.equal((await dialog.innerText()).split('?').length - 1, 1);
    const hints = await dialog.locator('.journal-cover-quote, [data-reflection-page] .modal-sub').allTextContents();
    assert.equal(hints.length, 11);
    assert.ok(hints.every(hint => hint.trim() && !hint.includes('?')));
    await dialog.getByRole('textbox', { name: 'Email address' }).fill('journey-check@example.test');
    assert.equal(await dialog.getByRole('textbox').count(), 1);
    await dialog.getByRole('button', { name: 'Continue →', exact: true }).click();
    await dialog.getByRole('alert').getByText('Could not open your reflection. Try again.').waitFor();
    assert.deepEqual(emailSubmissions, ['journey-check@example.test']);
    await dialog.getByRole('button', { name: 'Continue →', exact: true }).click();
    assert.deepEqual(emailSubmissions, ['journey-check@example.test', 'journey-check@example.test']);
    await dialog.getByRole('heading', { name: 'What should we call you?' }).waitFor();
    assert.equal(await dialog.getByRole('textbox', { name: 'Your answer' }).count(), 1);
    assert.equal(await dialog.getByRole('button', { name: 'Skip', exact: true }).count(), 0);
    assert.equal(sockets, 0);
    await page.screenshot({ path: path.join(snapshots, 'voice-note-mobile.png') });
    const record = dialog.getByRole('button', { name: 'Record', exact: true });
    const stop = dialog.getByRole('button', { name: 'Stop recording', exact: true });
    const saved = dialog.getByText('Voice note saved', { exact: true });
    async function makeNote() {
      await record.click();
      await stop.waitFor();
      await page.waitForTimeout(500);
      await stop.click();
    }
    await makeNote();
    await dialog.getByText('Try saving again.').waitFor();
    await dialog.getByRole('button', { name: 'Retry saving' }).click();
    await saved.waitFor();
    assert.equal(await page.locator('#notePlayback').isVisible(), true);
    await page.locator('#startCallFromModalBtn').click();
    await dialog.getByRole('heading', { name: 'What’s taking up most of your time right now?' }).waitFor();
    await page.reload();
    await dialog.getByRole('heading', { name: 'What’s taking up most of your time right now?' }).waitFor();
    const keys = [
      'role_or_context', 'roles_2027', 'q_2026_highlight', 'thankful_before_july',
      'ritual_2026', 'gift_2026', 'q_2027_goal', 'q_2027_blocker', 'q_priority',
    ];
    for (const key of keys) {
      await page.locator('#startCallFromModalBtn').click();
      await page.waitForFunction((key) => {
        const current = document.querySelector('[data-reflection-page]:not([hidden])');
        return current.dataset.reflectionPage !== key || !document.querySelector('#journeyTransition').hidden;
      }, key);
    }
    await dialog.getByRole('heading', { name: 'Roar with courage' }).waitFor();
    assert.equal(sockets, 0);
    assert.equal(await dialog.getByRole('button', { name: 'Continue with Hero' }).isDisabled(), true);
    await page.screenshot({ path: path.join(snapshots, 'roar-mobile.png') });
    await makeNote();
    await saved.waitFor();
    assert.equal(sockets, 0);
    await dialog.getByRole('button', { name: 'Continue with Hero' }).click();
    await page.getByText('I heard you say you want to open a studio.').waitFor({ timeout: 15000 });
    assert.equal(sockets, 1);
    await page.evaluate(() => window.fixtureCapture.getAudioTracks()[0].dispatchEvent(new Event('ended')));
    await page.getByText('Microphone disconnected. You can continue typing.').waitFor();
    assert.equal(sockets, 1);
    assert.equal(await page.getByRole('textbox', { name: 'Message' }).isEnabled(), true);
    assert.deepEqual(requests.filter(([method]) => method === 'DELETE').map(([, key]) => key), keys);
    assert.deepEqual(errors, []);
    assert.deepEqual(legacyScripts, [], "The Next.js journey must not request the legacy runtime");
    console.log('Mobile email, real browser recorder, save retry and playback, reload, ordered skip, quiet Roar, and gated Hero handoff passed.');

    profile = undefined;
    const typedPage = await browser.newPage({
      viewport: { width: 360, height: 740 }, reducedMotion: 'reduce',
      ...(!useFirefox && { isMobile: true, hasTouch: true }),
    });
    await typedPage.addInitScript(() => {
      window.micRequests = 0;
      window.voiceMetrics = [];
      window.addEventListener("manifest:voice-metric", (event) => window.voiceMetrics.push(event.detail));
      navigator.mediaDevices.getUserMedia = () => {
        window.micRequests++;
        return Promise.reject(Error('Microphone blocked'));
      };
    });
    await typedPage.route('**/api/journey**', mockJourney);
    await typedPage.routeWebSocket('**/ws/voice', mockVoice);
    await typedPage.goto(origin + "/?voiceMetrics=1");
    const setup = typedPage.getByRole('dialog');
    await setup.getByRole('textbox', { name: 'Email address' }).fill('typed@example.test');
    await setup.getByRole('button', { name: 'Continue →', exact: true }).click();
    assert.equal(await setup.getByRole('button', { name: 'Type instead' }).count(), 0);
    await setup.getByRole('textbox', { name: 'Your answer' }).waitFor();
    assert.equal(await setup.getByRole('button', { name: 'Record', exact: true }).isVisible(), true);
    await setup.getByRole('textbox', { name: 'Your answer' }).fill('Maya');
    await typedPage.screenshot({ path: path.join(snapshots, 'typed-calendar.png') });
    await typedPage.locator('#startCallFromModalBtn').click();
    await setup.getByRole('heading', { name: 'What’s taking up most of your time right now?' }).waitFor();
    assert.equal(profile.typed_answers.name, 'Maya');
    await setup.getByRole('button', { name: 'Back', exact: false }).click();
    assert.equal(await setup.getByRole('textbox', { name: 'Your answer' }).inputValue(), 'Maya');
    await setup.getByRole('textbox', { name: 'Your answer' }).fill('Maya Sharma');
    assert.equal(await typedPage.locator('#startCallFromModalBtn').isEnabled(), true);
    failNextTyped = true;
    await typedPage.locator('#startCallFromModalBtn').click();
    await setup.getByText('Try saving this answer again.').waitFor();
    assert.equal(await setup.getByRole('textbox', { name: 'Your answer' }).inputValue(), 'Maya Sharma');
    await typedPage.locator('#startCallFromModalBtn').click();
    for (const key of keys) {
      await typedPage.locator('#startCallFromModalBtn').click();
      await typedPage.waitForFunction((key) =>
        document.querySelector('[data-reflection-page]:not([hidden])').dataset.reflectionPage !== key
        || !document.querySelector('#journeyTransition').hidden, key);
    }
    await setup.getByRole('heading', { name: 'Roar with courage' }).waitFor();
    await setup.getByRole('textbox', { name: 'Your answer' }).fill('I want to open a studio.');
    await setup.getByRole('button', { name: 'Continue with Hero' }).click();
    await typedPage.getByText('I heard you say you want to open a studio.').waitFor({ timeout: 12000 });
    assert.equal(await typedPage.evaluate(() => window.micRequests), 0);
    assert.equal(sockets, 2);
    const chat = typedPage.getByRole('textbox', { name: 'Message' });
    await chat.fill('Playback fixture');
    await chat.press('Enter');
    const metric = await typedPage.waitForFunction(() => window.voiceMetrics.find(
      (item) => item.metric === 'first_audible_response' && item.input === 'text_submit'
    ));
    const playback = await metric.jsonValue();
    assert.equal(playback.clock, 'audio_output_timestamp');
    assert.ok(playback.duration_ms >= 0);
    let receiptDeadline;
    try {
      const received = await Promise.race([playbackReceipt, new Promise((_, reject) => {
        receiptDeadline = setTimeout(() => reject(new Error('Rendered audio never reported drain.')), 5000);
      })]);
      assert.equal(received, 'fixture-output');
    } finally {
      clearTimeout(receiptDeadline);
    }
    console.log("Synthetic first browser output sample (ms):", playback.duration_ms);
    await typedPage.clock.install();
    await chat.fill("Unanswered fixture");
    await chat.press("Enter");
    await typedPage.clock.fastForward(20000);
    await typedPage.getByText("HERO hasn't replied yet. Resume the session to try again.").waitFor();
    assert.equal(await typedPage.getByRole("button", { name: "Resume session" }).isEnabled(), true);
    console.log('Direct textarea, auto-save on Next, edit on Back, failed-save retry and typed Roar with microphone blocked passed.');

    const boardPage = await browser.newPage();
    const callId = '131666bb-cf88-4266-9f37-76de31d960a4';
    await boardPage.addInitScript(({ email, callId }) => {
      sessionStorage.setItem("hero_voice_journey_state", JSON.stringify({
        email, callCompleted: true, completedCallId: callId, transcript: [],
        boardData: { character_name: "Stale private title" },
      }));
    }, { email: profile.email, callId });
    await boardPage.route('**/api/journey', mockJourney);
    await boardPage.route('**/api/board/generate', route => {
      assert.deepEqual(route.request().postDataJSON(), { call_id: callId });
      return route.fulfill({ json: { status: "ok", board_data: {
        character_name: "The Artist", movie_scene: "Opening a pottery studio.",
        recommendations: [{ url: "javascript:alert(1)", title: "Invalid resource" }],
      } } });
    });
    await boardPage.goto(origin);
    await boardPage.getByRole("heading", { name: "The Artist" }).waitFor();
    assert.equal(await boardPage.getByText("Stale private title").count(), 0);
    assert.equal(await boardPage.getByText("Invalid resource").count(), 0);

    profile = undefined;
    const motionPage = await browser.newPage({ reducedMotion: "no-preference" });
    await motionPage.route('**/api/journey**', mockJourney);
    await motionPage.goto(origin);
    await motionPage.locator('#emailInput').waitFor();
    await motionPage.locator('.reflection-stars .current').waitFor();
    assert.equal(await motionPage.locator('.lotus-sky').evaluate(element =>
      element.getAnimations({ subtree: true }).some(animation => animation.animationName === 'lotus-breathe')), true);
  } finally {
    await browser.close();
  }
}

run().catch(error => { console.error(error); process.exitCode = 1; }).finally(() => server.close());
