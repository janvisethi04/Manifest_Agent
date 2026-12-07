// Use a 16 kHz mono PCM WAV of a test speaker describing a 2027 dream.
// Pass --publish-board to run the optional Miro check.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { setTimeout as delay } from "node:timers/promises";

const [service, wavFile, flag] = process.argv.slice(2);
if (!service || !wavFile) throw Error("Usage: node qa_voice_flow.mjs <app-url> <16k-mono.wav> [--publish-board]");
const base = new URL(service).origin;
const voiceUrl = base.replace(/^http/, "ws") + "/ws/voice";
const wav = await readFile(wavFile);

async function openCall(cookie) {
  const socket = new WebSocket(voiceUrl, { headers: { Cookie: cookie, Origin: base } });
  socket.binaryType = "arraybuffer";
  let pending;
  let failure;
  let turn = { user: "", hero: "", audio: 0 };
  function fail(error) {
    failure = error;
    pending?.reject(error);
  }
  const send = data => socket.send(JSON.stringify(data));
  socket.addEventListener("open", () => send({ type: "config", voice: "Aoede" }));
  socket.addEventListener("error", () => fail(Error("Voice WebSocket error")));
  socket.addEventListener("close", e => fail(Error("Voice WebSocket closed: " + e.code)));
  socket.addEventListener("message", ({ data }) => {
    if (data instanceof ArrayBuffer) {
      turn.audio += data.byteLength;
      return;
    }
    const message = JSON.parse(data);
    if (message.type === "error") return fail(Error(message.message));
    if (message.type === "ping") send({ type: "pong" });
    if (message.type === "transcript") turn[message.role] += message.text;
    if (message.type === "turn_complete" && turn.audio && turn.hero.trim()) {
      pending?.resolve(turn);
      turn = { user: "", hero: "", audio: 0 };
    }
  });
  const next = async command => {
    if (failure) throw failure;
    let timeout;
    try {
      const response = new Promise((resolve, reject) => {
        pending = { resolve, reject };
        timeout = setTimeout(() => reject(Error("No complete spoken response in 40 seconds")), 40000);
      });
      if (command) Promise.resolve().then(command).catch(fail);
      return await response;
    } finally {
      clearTimeout(timeout);
      pending = null;
    }
  };
  const end = () => {
    if (socket.readyState === WebSocket.OPEN) send({ type: "end" });
    socket.close();
  };
  try {
    return { socket, send, next, end, greeting: await next() };
  } catch (err) {
    end();
    throw err;
  }
}

{
  const email = "manifest-hero-flow-qa-" + Date.now() + "@example.com";
  const profile = await fetch(base + "/api/journey", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
    signal: AbortSignal.timeout(20000),
  });
  assert.equal(profile.status, 200);
  const cookie = profile.headers.getSetCookie()[0].split(";")[0];
  for (const prompt of [
    "name", "start_2026", "pride_before_july", "thankful_before_july", "pride_after_july",
    "thankful_after_july", "july_2026", "ritual_2026", "gift_2026", "meaning_2027",
  ]) {
    const skip = await fetch(base + "/api/journey/notes/" + prompt, { method: "DELETE", headers: { Cookie: cookie } });
    assert.equal(skip.status, 200);
  }
  const roar = await fetch(base + "/api/journey/notes/roar_2027", {
    method: "PUT", headers: { Cookie: cookie, "Content-Type": "audio/wav" },
    body: wav, signal: AbortSignal.timeout(40000),
  });
  assert.equal(roar.status, 200, await roar.text());
  const call = await openCall(cookie);
  const transcript = [{ role: "hero", text: call.greeting.hero.trim() }];
  console.log("Opening:", transcript[0].text);
  function append(reply, text = reply.user) {
    if (text.trim()) transcript.push({ role: "user", text: text.trim() });
    transcript.push({ role: "hero", text: reply.hero.trim() });
    console.log("User:", text.trim(), "\nHero:", reply.hero.trim());
  }
  try {
    assert.equal(wav.toString("ascii", 0, 4), "RIFF");
    assert.equal(wav.readUInt16LE(22), 1, "Use mono audio");
    assert.equal(wav.readUInt32LE(24), 16000, "Use 16 kHz audio");
    assert.equal(wav.readUInt16LE(34), 16, "Use 16-bit PCM");
    const data = wav.indexOf(Buffer.from("data"), 36);
    assert(data >= 36);
    const clip = wav.subarray(data + 8, data + 8 + Math.min(160000, wav.readUInt32LE(data + 4)));
    let micEnded = false;
    const spoken = await call.next(async () => {
      for (let offset = 0; offset < clip.length && !micEnded; offset += 3200) {
        call.socket.send(clip.subarray(offset, offset + 3200));
        await delay(100);
      }
      if (!micEnded) call.send({ type: "audio_stream_end" });
    });
    micEnded = true;
    assert.match(spoken.user, /pottery|class|2027/i);
    append(spoken);

    for (const text of [
      "Quick detour: my sister Nisha says my first pottery bowl looked like a UFO. It still makes me laugh.",
      "Back to the studio. I said I felt braver last year, but I'm drawing a blank on one real moment.",
      "Last December at the community workshop, the clay kept collapsing. I sat with three nervous beginners until all three finished their first mugs. I felt relieved and proud.",
      "That's what I want to be proud of by the end of 2027: creating a room where beginners feel at home. Call that version of me Maya in the Blue Apron. Let's skip discussing prices.",
    ]) {
      const reply = await call.next(() => call.send({ type: "text", text }));
      assert((reply.hero.match(/\?/g) || []).length <= 1, "Hero should ask at most one question per turn");
      if (text.includes("drawing a blank")) {
        assert.match(reply.hero, /one|remember|time|moment|occasion|example/i, "Ask for a real moment when the user is stuck");
      }
      append(reply, text);
    }

    const mirror = await call.next(() => call.send({ type: "wrap_up" }));
    append(mirror, "");
    assert.match(mirror.hero, /mugs|workshop|clay/i, "Closing should reflect the real grounding moment");
    assert.match(mirror.hero, /studio|beginners|apron/i, "Closing should connect it to the future");
    assert(!mirror.hero.includes("?"), "Closing should leave the user with the reflection");
  } finally {
    call.end();
  }

  if (flag !== "--publish-board") process.exit(0);
  const result = await fetch(base + "/api/board/generate", {
    method: "POST",
    headers: { Cookie: cookie, "Content-Type": "application/json" },
    body: JSON.stringify({ transcript }),
    signal: AbortSignal.timeout(150000),
  });
  assert.equal(result.status, 200);
  const board = await result.json();
  console.log(JSON.stringify(board, null, 2));
  assert.match(board.miro_board_url || "", /^https:\/\/miro\.com\/app\/board\//);
  assert.equal(Object.keys(board.board_data.facets).length, 6);
  assert.match(board.board_data.grounding_story, /mugs|workshop|beginners/i);
  assert.doesNotMatch(board.board_data.reflection.past_people, /Nisha/i);
  assert.match(board.board_data.reflection.emotion_words, /reliev|proud/i);
  assert(board.miro_images_added.includes("scene") && board.miro_images_added.includes("avatar"));
}
