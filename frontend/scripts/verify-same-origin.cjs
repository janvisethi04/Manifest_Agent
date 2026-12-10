const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");

async function main() {
  const origin = process.argv[2] || "http://127.0.0.1:8768";
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    const owner = await browser.newContext();
    const page = await owner.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(origin + "/?frontend=next");
    const modal = page.getByRole("dialog");
    assert.equal(await page.locator("#heroExperience").isVisible(), false);
    assert.equal(await page.locator("#emailForm").getAttribute("data-owner"), "react");
    assert.equal((await owner.request.get(origin + "/journey-runtime.js")).status(), 404);
    const email = "same-origin-parity-" + Date.now() + "@example.test";
    await modal.getByRole("textbox", { name: "What’s your email address?" }).fill(email);
    await modal.getByRole("button", { name: "Continue →", exact: true }).click();
    await modal.getByRole("heading", { name: "What should we call you?" }).waitFor();
    const cookie = (await owner.cookies()).find(cookie => cookie.name === "hero_journey");
    assert.ok(cookie?.httpOnly);
    if (origin.startsWith("https:")) assert.equal(cookie.secure, true);
    assert.equal((await (await owner.request.get(origin + "/api/journey")).json()).email, email);
    const other = await browser.newContext();
    assert.equal((await other.request.get(origin + "/api/journey")).status(), 401);
    await other.close();
    const anonymousResponse = await page.evaluate(() => new Promise(resolve => {
      const url = new URL("/ws/voice", location.href);
      url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
      const socket = new WebSocket(url);
      socket.onopen = () => { socket.close(); resolve(true); };
      socket.onclose = () => resolve(false);
    }));
    assert.equal(anonymousResponse, false, "A signed-in browser with unfinished priming should be denied a voice socket.");
    await page.goto(origin + "/legacy");
    await page.getByRole("heading", { name: "What should we call you?" }).waitFor();
    assert.equal(await page.evaluate(() => Boolean(window.manifestVoiceSession)), false);
    assert.equal((await (await owner.request.get(origin + "/api/journey")).json()).email, email);
    assert.deepEqual(errors, []);
    console.log("Same FastAPI origin and HTTP-only owner cookie validated on Next.js and legacy.");
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
