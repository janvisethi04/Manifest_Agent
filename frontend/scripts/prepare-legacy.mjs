import { mkdir, readFile, writeFile } from "node:fs/promises";

const source = await readFile(new URL("../../static/index.html", import.meta.url), "utf8");
const style = source.match(/<style>([\s\S]*?)<\/style>/i);
const body = source.match(/<body>([\s\S]*?)<\/body>/i);
const script = body?.[1].match(/<script>([\s\S]*?)<\/script>\s*$/i);
const playbackWorklet = script?.[1].match(/const playerCode = `([\s\S]*?)`;/);
const captureWorklet = script?.[1].match(/const workletCode = `([\s\S]*?)`;/);

if (!style || !body || !script || !playbackWorklet || !captureWorklet || (body[1].match(/<script\b/gi) || []).length !== 1) {
  throw new Error("The frozen HTML entry must contain one stylesheet and one final runtime script.");
}

const originalMarkup = body[1].slice(0, script.index);
const emailForm = /<form id="emailForm">[\s\S]*?<\/form>/;
const answerField = /<div class="typed-note">\s*<label for="typedReply">[\s\S]*?<\/textarea>\s*<\/div>/;
const calendar = /<form id="questionnaireForm">[\s\S]*?<\/form>/;
const stages = /<div id="journeyTransition"[^>]*>[\s\S]*?<\/section>(?=\s*<div id="noteRecorder")/;
const heroStatus = /<div id="statusPill"[^>]*>[\s\S]*?<\/div>/;
const heroOrb = /<div class="orb-stage"[^>]*>[\s\S]*?<\/div>(?=\s*<div id="memoryBadge")/;
const heroVoiceButtons = /<div class="dock-box">\s*<button id="muteBtn"[\s\S]*?<\/select>\s*<\/div>/;
const heroChatForm = /<form id="textForm"[^>]*>[\s\S]*?<\/form>/;
if (![emailForm, answerField, calendar, stages, heroStatus, heroOrb, heroVoiceButtons, heroChatForm]
  .every(pattern => pattern.test(originalMarkup))) {
  throw new Error("A legacy journey markup boundary is missing.");
}
const markup = originalMarkup
  .replace(emailForm, '<div id="reactPrimingEmailSlot" style="display: contents"></div>')
  .replace(answerField, '<div id="reactPrimingAnswerSlot" style="display: contents"></div>')
  .replace(calendar, '<div id="reactCalendarSlot" style="display: contents"></div>')
  .replace(stages, '<div id="reactStagesSlot" style="display: contents"></div>')
  .replace(heroStatus, '<div id="reactHeroStatusSlot" style="display: contents"></div>')
  .replace(heroOrb, '<div id="reactHeroOrbSlot" style="display: contents"></div>')
  .replace(heroVoiceButtons, '<div id="reactVoiceButtonsSlot" style="display: contents"></div>')
  .replace(heroChatForm, '<div id="reactChatFormSlot" style="display: contents"></div>')
  .replace('<div id="emptyState"', '<div id="reactVoiceTranscriptSlot" style="display: contents"></div><div id="emptyState"');
await Promise.all([
  mkdir(new URL("../generated/", import.meta.url), { recursive: true }),
  mkdir(new URL("../public/", import.meta.url), { recursive: true }),
]);
await Promise.all([
  writeFile(new URL("../generated/journey.ts", import.meta.url), `export const journeyMarkup = ${JSON.stringify(markup)};\n`),
  writeFile(new URL("../generated/journey.css", import.meta.url), style[1]),
  writeFile(new URL("../generated/playback-worklet.ts", import.meta.url), `export const playerWorkletSource = ${JSON.stringify(playbackWorklet[1])};\n`),
  writeFile(new URL("../generated/capture-worklet.ts", import.meta.url), `export const captureWorkletSource = ${JSON.stringify(captureWorklet[1])};\n`),
  writeFile(new URL("../public/journey-runtime.js", import.meta.url), script[1]),
]);
