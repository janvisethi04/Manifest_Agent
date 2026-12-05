// Run against a configured local or deployed service. Add a 16 kHz mono PCM WAV
// as the second argument to exercise microphone streaming and publish one QA board.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { setTimeout as delay } from "node:timers/promises";

const [service, wavFile] = process.argv.slice(2);
if (!service) throw Error("Usage: node qa_voice_flow.mjs <app-url> [16k-mono.wav]");
const base = new URL(service).origin;
const voiceUrl = base.replace(/^http/, "ws") + "/ws/voice";

async function openCall(profile = {}) {
  const socket = new WebSocket(voiceUrl);
  socket.binaryType = "arraybuffer";
  let pending;
  let failure;
  let turn = { user: "", hero: "", audio: 0 };
  function fail(error) {
    failure = error;
    pending?.reject(error);
  }
  const send = data => socket.send(JSON.stringify(data));
  socket.addEventListener("open", () => send({ type: "config", voice: "Aoede", ...profile }));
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

const cold = await openCall();
try {
  const result = await cold.next(() => cold.send({ type: "text", text: "What is Manifest 2027 for? Explain it in your own words." }));
  console.log("Cold purpose:", result.hero.trim());
  assert.match(result.hero, /2027|year ahead/i);
  assert.match(result.hero, /board|visual/i);
  assert.match(result.hero, /past|already|done|2026|moment|evidence|proof|experience/i);
} finally {
  cold.end();
}

if (wavFile) {
  const email = "manifest-hero-flow-qa-" + Date.now() + "@example.com";
  const user_name = "Maya";
  const questionnaire = {
    pride_2026: "I got braver about helping people, but it is hard to pin down one moment.",
    meaning_2027: "A sunlit pottery studio with free Saturday classes for my neighbors.",
    future_self: "Welcome nervous beginners in my blue apron without overthinking it.",
    people_support: "I would text my sister Nisha first.",
    next_prototype: "Text three neighbors this weekend to invite them to a practice class.",
  };
  const profile = await fetch(base + "/api/onboarding", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, user_name, questionnaire }),
    signal: AbortSignal.timeout(20000),
  });
  assert.equal(profile.status, 200);
  const saved = (await profile.json()).questionnaire;
  for (const [key, value] of Object.entries(questionnaire)) assert.equal(saved[key], value);
  const call = await openCall({ email, user_name });
  const transcript = [{ role: "hero", text: call.greeting.hero.trim() }];
  console.log("Opening:", transcript[0].text);
  function append(reply, text = reply.user) {
    if (text.trim()) transcript.push({ role: "user", text: text.trim() });
    transcript.push({ role: "hero", text: reply.hero.trim() });
    console.log("User:", text.trim(), "\nHero:", reply.hero.trim());
  }
  try {
    const wav = await readFile(wavFile);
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

  const result = await fetch(base + "/api/board/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, user_name, transcript }),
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
